"""私聊接口：管理员与骑手/学生的一对一沟通（消息中心「私聊」栏板）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..security import parse_token
from ..services import chat_service

router = APIRouter(prefix="/api/chats", tags=["chats"])


class ThreadCreate(BaseModel):
    receiver_user_id: int
    order_id: int | None = None
    content: str = ""


class MessageCreate(BaseModel):
    content: str


def _current(x_auth_token: str | None) -> tuple[int, str]:
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    return current


@router.get("/contacts")
def contacts(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    user_id, role = _current(x_auth_token)
    return chat_service.list_contacts(db, user_id, role)


@router.get("/threads")
def threads(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    user_id, _ = _current(x_auth_token)
    return chat_service.list_threads(db, user_id)


@router.post("/threads")
def create_thread(
    payload: ThreadCreate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user_id, role = _current(x_auth_token)
    thread = chat_service.start_thread(
        db, user_id, role, payload.receiver_user_id, payload.order_id, payload.content
    )
    if not thread:
        raise HTTPException(403, "该对象暂不支持私聊")
    return thread


@router.get("/threads/{thread_id}/messages")
def messages(
    thread_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user_id, _ = _current(x_auth_token)
    return chat_service.list_messages(db, thread_id, user_id)


@router.post("/threads/{thread_id}/messages")
def send(
    thread_id: int,
    payload: MessageCreate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user_id, _ = _current(x_auth_token)
    msg = chat_service.send_message(db, thread_id, user_id, payload.content)
    if not msg:
        raise HTTPException(403, "无权在该会话中发言")
    return msg


@router.delete("/contacts/{peer_id}")
def delete_contact(
    peer_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """从我的联系人列表移除（隐藏）。有新的订单往来时会自动重新出现。"""
    user_id, _ = _current(x_auth_token)
    ok = chat_service.hide_contact(db, user_id, peer_id)
    if not ok:
        raise HTTPException(400, "无法移除该联系人")
    return {"removed": True, "peer_id": peer_id}


@router.post("/contacts/{peer_id}/restore")
def restore_contact(
    peer_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """撤销隐藏。"""
    user_id, _ = _current(x_auth_token)
    ok = chat_service.restore_contact(db, user_id, peer_id)
    if not ok:
        raise HTTPException(404, "该联系人未被隐藏")
    return {"restored": True, "peer_id": peer_id}
