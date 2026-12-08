"""轨迹与日志路由。鉴权：读轨迹需订单归属权限，补录节点仅骑手本人订单或管理员。"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..constants import DELIVERY_ROLES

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
    if current[1] not in ("admin", *DELIVERY_ROLES):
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


@router.post("/{order_id}/ping")
def report_ping(
    order_id: int,
    payload: schemas.PingCreate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """配送侧或管理员上报一次位置心跳（前端每 5 秒自动调用）。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    order = db.get(models.Order, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    uid, role = current
    if role not in ("admin", *DELIVERY_ROLES):
        raise HTTPException(403, "只有配送侧或管理员可上报位置")
    if role != "admin" and not order_access.can_write_order(db, order, current):
        raise HTTPException(403, "只能上报自己负责的订单")

    # 同一订单同一人 3 秒内重复上报就不再落库（防止误触发抖动）
    last = db.scalar(
        select(models.OrderPing)
        .where(models.OrderPing.order_id == order_id, models.OrderPing.user_id == uid)
        .order_by(models.OrderPing.created_at.desc())
        .limit(1)
    )
    now_ts = datetime.now()
    if last and (now_ts - last.created_at).total_seconds() < 3:
        return {"skipped": True, "id": last.id}

    ping = models.OrderPing(
        order_id=order_id,
        user_id=uid,
        latitude=float(payload.latitude),
        longitude=float(payload.longitude),
        accuracy=payload.accuracy,
        source=(payload.source or "browser")[:16],
    )
    db.add(ping)
    db.commit()
    db.refresh(ping)
    return {"id": ping.id, "at": ping.created_at.isoformat()}


@router.get("/{order_id}/pings")
def list_pings(
    order_id: int,
    limit: int = 240,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """取订单最近的位置点（默认 240 条，5 秒一条约 20 分钟）。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    order = db.get(models.Order, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_access_order(db, order, current):
        raise HTTPException(403, "无权访问该订单")
    rows = list(
        db.scalars(
            select(models.OrderPing)
            .where(models.OrderPing.order_id == order_id)
            .order_by(models.OrderPing.created_at.desc())
            .limit(max(1, min(limit, 2000)))
        ).all()
    )
    rows.reverse()
    return [
        {
            "lat": p.latitude, "lng": p.longitude, "accuracy": p.accuracy,
            "source": p.source, "at": p.created_at.isoformat(),
        }
        for p in rows
    ]
