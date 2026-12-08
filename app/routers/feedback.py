# -*- coding: utf-8 -*-
"""反馈报修：平台系统问题（bug / 数据错误 / 功能异常）。

与订单异常分开：这里没有订单，是「系统本身出问题」，需要优先通知管理员。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..security import parse_token
from ..services import notification_service

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

PRIORITY_LABELS = {"P1": "紧急", "P2": "一般", "P3": "建议"}
STATUS_LABELS = {"pending": "待处理", "handling": "处理中", "resolved": "已解决", "closed": "已关闭"}


def _to_dict(fb: models.Feedback) -> dict:
    return {
        "id": fb.id,
        "title": fb.title,
        "description": fb.description,
        "photos": fb.photos or [],
        "reporter_name": fb.reporter_name,
        "reporter_role": fb.reporter_role,
        "priority": fb.priority,
        "priority_label": PRIORITY_LABELS.get(fb.priority, ""),
        "status": fb.status,
        "status_label": STATUS_LABELS.get(fb.status, ""),
        "created_at": fb.created_at.isoformat(timespec="seconds") if fb.created_at else "",
        "handled_at": fb.handled_at.isoformat(timespec="seconds") if fb.handled_at else "",
        "handler_name": fb.handler_name,
        "handle_note": fb.handle_note,
    }


@router.post("")
def create_feedback(
    payload: schemas.FeedbackCreate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """提交反馈报修。平台问题默认高优先级，并立即通知管理员。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    uid, role = current
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(400, "请填写问题标题")

    user = db.get(models.User, uid)
    fb = models.Feedback(
        title=title[:120],
        description=(payload.description or "").strip(),
        photos=payload.photos or [],
        reporter_user_id=uid,
        reporter_name=user.name if user else "",
        reporter_role=role,
        priority="P1",          # 系统问题一律按紧急，优先处理
        status="pending",
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)

    # 通知管理员
    try:
        notification_service.notify(
            db, 0, "系统反馈报修", "【%s】%s" % (fb.reporter_name or "用户", fb.title),
            target_role="admin", event_type="feedback",
        )
    except Exception:
        pass

    return _to_dict(fb)


@router.get("")
def list_feedback(
    status: str | None = None,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """反馈列表。管理员看全部，其他角色只看自己提交的。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    uid, role = current
    stmt = select(models.Feedback).order_by(models.Feedback.created_at.desc())
    if role != "admin":
        stmt = stmt.where(models.Feedback.reporter_user_id == uid)
    if status:
        stmt = stmt.where(models.Feedback.status == status)
    return [_to_dict(f) for f in db.scalars(stmt.limit(200)).all()]


@router.patch("/{feedback_id}")
def handle_feedback(
    feedback_id: int,
    payload: schemas.FeedbackHandle,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """管理员处理反馈。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可处理反馈")
    fb = db.get(models.Feedback, feedback_id)
    if fb is None:
        raise HTTPException(404, "反馈不存在")
    if payload.status not in STATUS_LABELS:
        raise HTTPException(400, "状态不合法")
    fb.status = payload.status
    fb.handle_note = payload.handle_note or fb.handle_note
    fb.handler_name = "管理员"
    fb.handled_at = datetime.now()
    db.commit()
    db.refresh(fb)
    return _to_dict(fb)
