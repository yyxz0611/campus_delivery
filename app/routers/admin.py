"""管理员路由：人员管理。仅管理员可访问（3.4 鉴权收口）。

鉴权在函数体内显式判定（与 orders / anomalies 等路由同一风格），
既保证 HTTP 层的 401 / 403 语义，也便于不依赖 socket 的服务层级回归测试。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .. import schemas
from ..database import get_db
from ..security import parse_token
from ..services import admin_service

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _require_admin(x_auth_token: str | None) -> tuple[int, str]:
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] != "admin":
        raise HTTPException(403, "仅管理员可访问该接口")
    return current


@router.get("/users")
def list_users(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    return admin_service.list_users(db)


@router.get("/users/{user_id}")
def user_detail(user_id: int, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    detail = admin_service.get_user_detail(db, user_id)
    if detail is None:
        raise HTTPException(404, "用户不存在")
    return detail


@router.post("/users/{user_id}/reset-password")
def reset_password(
    user_id: int,
    payload: schemas.AdminResetPasswordRequest,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    try:
        admin_service.reset_user_password(db, user_id, payload.role, payload.new_password)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/users/{user_id}/credentials/{role}")
def remove_role(
    user_id: int,
    role: str,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    try:
        admin_service.remove_role(db, user_id, role)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/users/{user_id}")
def delete_user(user_id: int, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    try:
        admin_service.delete_user(db, user_id)
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/users/{user_id}/orders")
def user_orders(user_id: int, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    return admin_service.user_orders(db, user_id)