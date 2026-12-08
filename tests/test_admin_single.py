# -*- coding: utf-8 -*-
"""单一管理员约束回归测试。

守护「全系统只允许一个 admin」这条业务约定：
  1. 注册接口不能创建 admin
  2. ensure_builtin_admin 幂等，且已有 admin 时不会因配置变更再建一个
  3. 人员管理不能删除管理员 / 不能解绑 admin 角色
  4. count_admins 恒 ≤ 1
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ["DATABASE_URL"] = f"sqlite:///{BASE / 'test_tmp.db'}"
os.environ["REDIS_URL"] = ""

import pytest  # noqa: E402

from app import models  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services import admin_service, auth_service  # noqa: E402

Base.metadata.create_all(bind=engine)


@pytest.fixture()
def db():
    session = SessionLocal()
    # 只清理本测试关心的数据，避免影响其它测试
    session.query(models.UserCredential).filter(
        models.UserCredential.role == "admin"
    ).delete(synchronize_session=False)
    session.commit()
    try:
        yield session
    finally:
        session.close()


def test_register_rejects_admin_role(db):
    """注册接口白名单不含 admin。"""
    assert "admin" not in auth_service.SIGNUP_ROLES
    with pytest.raises(ValueError):
        auth_service.register(
            db, name="想当管理员", phone="13600000001",
            email="13600000001@test.com", password="Pass1234", role="admin",
        )


def test_ensure_builtin_admin_is_idempotent(db):
    """重复调用不会产生第二个 admin。"""
    before = auth_service.count_admins(db)
    auth_service.ensure_builtin_admin(db, "13600000002", "Pass1234")
    auth_service.ensure_builtin_admin(db, "13600000002", "Pass1234")
    auth_service.ensure_builtin_admin(db, "13600000002", "Pass1234")
    after = auth_service.count_admins(db)
    assert after - before <= 1, "ensure_builtin_admin 不应重复创建"
    assert auth_service.count_admins(db) <= 1


def test_second_admin_phone_does_not_create_another(db):
    """已有 admin 时，改成另一个手机号也不会新建第二个管理员。"""
    auth_service.ensure_builtin_admin(db, "13600000003", "Pass1234")
    assert auth_service.count_admins(db) == 1

    # 模拟运维把 ADMIN_PHONE 改成另一个号
    auth_service.ensure_builtin_admin(db, "13600000004", "Pass1234")
    assert auth_service.count_admins(db) == 1, "改配置不应产生第二个 admin"

    # 原 admin 仍然有效
    owners = [
        u.name for u in db.query(models.User).all()
        if any(c.role == "admin" for c in u.credentials)
    ]
    assert len(owners) == 1


def test_cannot_delete_or_demote_admin(db):
    """人员管理里不能删管理员、不能解绑 admin 角色。"""
    auth_service.ensure_builtin_admin(db, "13600000005", "Pass1234")
    admin_user = next(
        (u for u in db.query(models.User).all()
         if any(c.role == "admin" for c in u.credentials)),
        None,
    )
    assert admin_user is not None

    with pytest.raises(ValueError):
        admin_service.delete_user(db, admin_user.id)

    with pytest.raises(ValueError):
        admin_service.remove_role(db, admin_user.id, "admin")


def test_no_promote_path_in_admin_service(db):
    """admin_service 不暴露「添加角色/提升为管理员」的能力。"""
    public = [n for n in dir(admin_service) if not n.startswith("_")]
    promote_like = [n for n in public if n.lower() in
                    ("add_role", "grant_role", "promote", "set_role", "upsert_role")]
    assert promote_like == [], f"不应存在提权入口: {promote_like}"
