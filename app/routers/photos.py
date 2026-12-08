"""照片上传与审核路由：仅管理员和骑手可上传，必须指定配送节点。"""
from __future__ import annotations

import base64
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import models
from ..constants import DELIVERY_ROLES, PHOTO_AUDIT_STATUS_LABELS, PHOTO_AUDIT_TITLE_LABELS
from ..config import settings
from ..database import get_db
from ..security import parse_token
from ..services import order_access, photo_service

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
    if current[1] not in ("admin", *DELIVERY_ROLES):
        raise HTTPException(403, "仅管理员与骑手可上传照片")
    user_id, role = current
    order = db.get(models.Order, payload.order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")

    if role in DELIVERY_ROLES and order.rider_user_id != user_id:
        raise HTTPException(403, "只能为自己负责的订单上传照片")

    node = db.get(models.DeliveryNode, payload.node_id)
    if node is None or node.order_id != payload.order_id:
        raise HTTPException(400, "配送节点不存在或不属于该订单")

    try:
        photo = photo_service.save_node_photo(
            db, order, node, payload.file_base64, payload.file_ext
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    status = photo.audit_status
    reason = photo.reject_reason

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
    if current[1] not in ("admin", *DELIVERY_ROLES):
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