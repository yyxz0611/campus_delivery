# -*- coding: utf-8 -*-
"""节点照片保存与审核：落盘 → 图像审核 → 入库 → 通知 → 风险复核。

抽成服务是为了让「推进订单状态时必须带照片」和「单独上传照片」走同一套逻辑。
"""
from __future__ import annotations

import base64
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..constants import PHOTO_AUDIT_STATUS_LABELS, PHOTO_AUDIT_TITLE_LABELS
from . import image_audit, notification_service, risk_monitor_service


def save_node_photo(
    db: Session,
    order: models.Order,
    node: models.DeliveryNode,
    file_base64: str,
    file_ext: str = "jpg",
) -> models.PhotoRecord:
    """把一张 base64 照片挂到指定节点上并完成审核。"""
    try:
        data = base64.b64decode(file_base64)
    except Exception:
        raise ValueError("base64 解码失败")
    if not data:
        raise ValueError("照片内容为空")

    ext = (file_ext or "jpg").lstrip(".").lower()
    if ext not in {"jpg", "jpeg", "png", "webp"}:
        ext = "jpg"

    fname = f"{order.id}_{uuid.uuid4().hex[:12]}.{ext}"
    rel_path = f"uploads/{fname}"
    abs_path = settings.upload_dir / fname
    abs_path.write_bytes(data)

    status, result, reason = image_audit.audit_image(
        data,
        expected_order_no=order.order_no,
        expected_room=order.dorm_room,
    )

    photo = models.PhotoRecord(
        order_id=order.id,
        node_id=node.id,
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

    status_label = PHOTO_AUDIT_STATUS_LABELS.get(status, status)
    title_label = PHOTO_AUDIT_TITLE_LABELS.get(status, "照片审核")
    detail = f"{('：' + reason) if reason else ''}"
    notification_service.notify(
        db, order.id, title_label,
        f"订单 {order.order_no} 节点照片{status_label}{detail}",
        target_role="admin", event_type="photo_audit",
    )
    if order.rider_user_id:
        notification_service.notify(
            db, order.id, title_label,
            f"你负责的订单 {order.order_no} 节点照片{status_label}{detail}",
            target_user_id=order.rider_user_id, event_type="photo_audit",
        )

    risk_monitor_service.check_order_risk(db, order)
    return photo
