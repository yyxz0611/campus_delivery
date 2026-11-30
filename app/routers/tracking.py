"""轨迹与日志路由。鉴权：读轨迹需订单归属权限，补录节点仅骑手本人订单或管理员。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas

from ..database import get_db
from ..security import parse_token
from ..services import order_access, tracking_service

router = APIRouter(prefix="/api/tracking", tags=["tracking"])


@router.get("/{order_id}")
def trajectory(
    order_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    order = db.get(models.Order, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_access_order(db, order, current):
        raise HTTPException(403, "无权查看该订单的轨迹")
    return tracking_service.get_trajectory(db, order_id)


@router.post("/nodes")
def add_node(
    payload: schemas.NodeCreate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] not in ("admin", "rider"):
        raise HTTPException(403, "学生不能补录轨迹节点")
    order = db.get(models.Order, payload.order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_write_order(db, order, current):
        raise HTTPException(403, "只能为自己负责的订单补录节点")
    node = tracking_service.add_node(
        db,
        payload.order_id,
        payload.node_type,
        lon=payload.longitude,
        lat=payload.latitude,
        courier=payload.courier_name,
        vehicle=payload.vehicle_id,
        note=payload.note,
        occurred_at=payload.occurred_at,
    )
    return {"id": node.id, "node_type": node.node_type}


@router.get("/log/{order_no}")
def full_log(
    order_no: str,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    order = db.query(models.Order).filter(models.Order.order_no == order_no).first()
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_access_order(db, order, current):
        raise HTTPException(403, "无权查看该订单的日志")
    log = tracking_service.full_log(db, order_no)
    if not log:
        raise HTTPException(404, "订单不存在")
    return log