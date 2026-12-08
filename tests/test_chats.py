"""私聊（管理员 ↔ 骑手/学生）回归测试：会话可见性、发言权限、未读数。"""
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ["DATABASE_URL"] = f"sqlite:///{BASE / 'test_tmp.db'}"
os.environ["REDIS_URL"] = ""

import pytest  # noqa: E402

from app import models  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.routers import chats  # noqa: E402
from app.services import auth_service  # noqa: E402

Base.metadata.create_all(bind=engine)


@pytest.fixture()
def db():
    session = SessionLocal()
    for model in (models.ChatMessage, models.ChatThread):
        session.query(model).delete()
    session.commit()
    try:
        yield session
    finally:
        session.close()


def _user(db, name, phone, role):
    """测试用建号：管理员走内置凭据（注册接口只开放配送侧/学生）。"""
    if role == "admin":
        user = models.User(name=name, phone=phone, email=f"{phone}@test.com")
        db.add(user)
        db.commit()
        db.refresh(user)
        db.add(models.UserCredential(
            user_id=user.id, role="admin",
            password_hash=auth_service._hash_password("Pass1234"),
        ))
        db.commit()
        return user
    user, _ = auth_service.register(
        db, name=name, phone=phone, email=f"{phone}@test.com", password="Pass1234", role=role
    )
    return user


def test_admin_and_student_chat(db):
    admin = _user(db, "私聊管理员", "13770000001", "admin")
    student = _user(db, "私聊学生", "13770000002", "student")

    thread = chats.create_thread(
        chats.ThreadCreate(receiver_user_id=student.id, content="你的订单到楼下了"),
        x_auth_token=_token(admin, "admin"),
        db=db,
    )
    assert thread["id"]
    assert thread["peer"]["name"] == "私聊学生"

    sent = chats.send(
        thread["id"], chats.MessageCreate(content="收到，马上下来"),
        x_auth_token=_token(student, "student"),
        db=db,
    )
    assert sent["content"] == "收到，马上下来"

    # 双方都能看到会话
    admin_threads = chats.threads(x_auth_token=_token(admin, "admin"), db=db)
    student_threads = chats.threads(x_auth_token=_token(student, "student"), db=db)
    assert len(admin_threads) == 1 and len(student_threads) == 1
    assert admin_threads[0]["last_message"] == "收到，马上下来"


def test_outside_user_cannot_read_thread(db):
    admin = _user(db, "私聊管理员2", "13770000003", "admin")
    student = _user(db, "私聊学生2", "13770000004", "student")
    other = _user(db, "私聊学生3", "13770000005", "student")

    thread = chats.create_thread(
        chats.ThreadCreate(receiver_user_id=student.id, content="你好"),
        x_auth_token=_token(admin, "admin"),
        db=db,
    )
    # 第三方看不到消息
    assert chats.messages(thread["id"], x_auth_token=_token(other, "student"), db=db) == []
    # 第三方也不能发言
    with pytest.raises(Exception):
        chats.send(
            thread["id"], chats.MessageCreate(content="插一句"),
            x_auth_token=_token(other, "student"), db=db,
        )


def test_delivery_side_cannot_chat_with_student(db):
    rider = _user(db, "私聊配送员", "13770000006", "driver")
    student = _user(db, "私聊学生4", "13770000007", "student")
    with pytest.raises(Exception):
        chats.create_thread(
            chats.ThreadCreate(receiver_user_id=student.id, content="在吗"),
            x_auth_token=_token(rider, "driver"), db=db,
        )


def test_unread_count_drops_after_reading(db):
    admin = _user(db, "私聊管理员3", "13770000008", "admin")
    student = _user(db, "私聊学生5", "13770000009", "student")
    thread = chats.create_thread(
        chats.ThreadCreate(receiver_user_id=student.id, content="第一条"),
        x_auth_token=_token(admin, "admin"), db=db,
    )
    chats.send(
        thread["id"], chats.MessageCreate(content="第二条"),
        x_auth_token=_token(admin, "admin"), db=db,
    )

    student_threads = chats.threads(x_auth_token=_token(student, "student"), db=db)
    assert student_threads[0]["unread"] == 2, student_threads

    chats.messages(thread["id"], x_auth_token=_token(student, "student"), db=db)
    student_threads = chats.threads(x_auth_token=_token(student, "student"), db=db)
    assert student_threads[0]["unread"] == 0, student_threads


def test_contacts_scope_by_role(db):
    admin = _user(db, "私聊管理员4", "13770000010", "admin")
    rider = _user(db, "私聊配送员2", "13770000011", "driver")
    student = _user(db, "私聊学生6", "13770000012", "student")

    admin_contacts = chats.contacts(x_auth_token=_token(admin, "admin"), db=db)
    names = {c["name"] for c in admin_contacts}
    assert "私聊配送员2" in names and "私聊学生6" in names

    student_contacts = chats.contacts(x_auth_token=_token(student, "student"), db=db)
    assert all(c["role"] == "管理员" for c in student_contacts), student_contacts


def _token(user, role):
    from app.security import make_token

    return make_token(user.id, role)