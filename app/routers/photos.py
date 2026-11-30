"""照片上传与审核路由：仅管理员和骑手可上传，必须指定配送节点。"""
from __future__ import annotations

import base64
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import models
from ..constants import PHOTO_AUDIT_STATUS_LABELS, PHOTO_AUDIT_TITLE_LABELS
from ..config import settings
from ..database import get_db
from ..security import parse_token
from ..services import image_audit, notification_service, order_access, risk_monitor_service

router = APIRouter(prefix="/api/photos", tags=["photos"])

STATUS_LABELS = PHOTO_AUDIT_STATUS_LABELS
TITLE_LABELS = PHOTO_AUDIT_TITLE_LABELS


class PhotoUpload(BaseModel):
    order_id: int
    node_id: int
    file_base64: str
    file_ext: str = "jpg"
    expected_order_no: str = ""
    expected_room: str = ""


@router.post("/upload")
def upload_photo(
    payload: PhotoUpload,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] not in ("admin", "rider"):
        raise HTTPException(403, "仅管理员与骑手可上传照片")
    user_id, role = current
    order = db.get(models.Order, payload.order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")

    if role == "rider" and order.rider_user_id != user_id:
        raise HTTPException(403, "只能为自己负责的订单上传照片")

    node = db.get(models.DeliveryNode, payload.node_id)
    if node is None or node.order_id != payload.order_id:
        raise HTTPException(400, "配送节点不存在或不属于该订单")

    try:
        data = base64.b64decode(payload.file_base64)
    except Exception:
        raise HTTPException(400, "base64 解码失败")

    fname = f"{payload.order_id}_{uuid.uuid4().hex[:12]}.{payload.file_ext}"
    rel_path = f"uploads/{fname}"
    abs_path = settings.upload_dir / fname
    abs_path.write_bytes(data)

    status, result, reason = image_audit.audit_image(
        data,
        expected_order_no=order.order_no,
        expected_room=order.dorm_room,
    )

    photo = models.PhotoRecord(
        order_id=payload.order_id,
        node_id=payload.node_id,
        file_path=rel_path,
        audit_status=status,
        audit_metrics=image_audit.analyze_image(data),
        audit_result=result,
        reject_reason=reason,
        uploaded_at=datetime.now(),
    )
    db.add(photo)
    db.commit()
    db.refresh(photo)

    status_label = STATUS_LABELS.get(status, status)
    detail = f"{('：' + reason) if reason else ''}"
    notification_service.notify(
        db,
        order.id,
        f"照片审核{status_label}",
        f"订单 {order.order_no} 节点照片审核{status_label}{detail}",
        target_role="admin",
        event_type="photo_audit",
    )
    if order.rider_user_id:
        notification_service.notify(
            db,
            order.id,
            f"照片审核{status_label}",
            f"你负责的订单 {order.order_no} 节点照片审核{status_label}{detail}",
            target_user_id=order.rider_user_id,
            event_type="photo_audit",
        )

    risk_monitor_service.check_order_risk(db, order)

    return {
        "id": photo.id,
        "order_id": photo.order_id,
        "node_id": photo.node_id,
        "file_path": photo.file_path,
        "audit_status": photo.audit_status,
        "audit_metrics": photo.audit_metrics,
        "audit_result": photo.audit_result,
        "reject_reason": photo.reject_reason,
    }


@router.get("/{photo_id}")
def get_photo(
    photo_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] not in ("admin", "rider"):
        raise HTTPException(403, "学生不能查看交接照片")
    photo = db.get(models.PhotoRecord, photo_id)
    if photo is None:
        raise HTTPException(404, "照片不存在")
    order = db.get(models.Order, photo.order_id)
    if order is None or not order_access.can_access_order(db, order, current):
        raise HTTPException(403, "无权查看该照片")
    return {
        "id": photo.id,
        "order_id": photo.order_id,
        "node_id": photo.node_id,
        "file_path": photo.file_path,
        "audit_status": photo.audit_status,
        "audit_metrics": photo.audit_metrics,
        "audit_result": photo.audit_result,
        "reject_reason": photo.reject_reason,
    }