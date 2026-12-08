"""订单相关路由。鉴权：读订单按归属权限，推进状态仅骑手本人订单或管理员。"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas

from ..constants import DELIVERY_ROLES, NODE_LABELS, PHOTO_REQUIRED_NODES, STATUS_TO_NODE
from ..database import get_db
from ..security import parse_token
from ..services import notification_service, order_access, order_service, photo_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=schemas.OrderOut)
def create_order(payload: schemas.OrderCreate, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    if order_service.get_order_by_no(db, payload.order_no):
        raise HTTPException(400, f"订单号 {payload.order_no} 已存在")
    current = parse_token(x_auth_token)
    rider_id = current[0] if current and current[1] in DELIVERY_ROLES else None
    order = order_service.create_order(db, payload, rider_user_id=rider_id)
    if payload.source == "manual":
        rider_name = ""
        if order.rider_user_id:
            rider_row = db.get(models.User, order.rider_user_id)
            rider_name = rider_row.name if rider_row else ""
        notification_service.notify_for_order(
            db,
            order,
            "订单录入",
            f"订单 {order.order_no} 已录入",
            event_type="order_created",
            variants={
                "admin": (
                    "订单录入",
                    f"订单 {order.order_no}（学生 {order.customer_name}，{order.dorm_building} {order.dorm_room}）已录入，骑手：{rider_name or '未指派'}",
                ),
                "driver": ("订单录入", f"你负责的订单 {order.order_no} 已成功录入，请及时取餐配送"),
                "student": ("订单录入", f"你的订单 {order.order_no} 已由骑手 {rider_name or '平台'} 录入，将为你配送"),
            },
            include_rider=True,
        )
    return order


@router.post("/batch")
def batch_create(payload: schemas.OrderBatchCreate, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    current = parse_token(x_auth_token)
    rider_id = current[0] if current and current[1] in DELIVERY_ROLES else None
    orders = order_service.batch_create(db, payload.orders, rider_user_id=rider_id)
    return {"created": len(orders), "orders": [order_service.to_dict(o) for o in orders]}


@router.get("")
def list_orders(status: str | None = None, keyword: str | None = None, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    orders = order_service.list_orders(db, status=status, keyword=keyword, current=current)
    anomaly_ids = set(db.scalars(select(models.Anomaly.order_id)).all())
    return [order_service.to_dict(o, o.id in anomaly_ids) for o in orders]


@router.get("/directory")
def order_directory(
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """录单补全用目录：可见范围内出现过的「楼栋 / 姓名+楼栋+寝室」组合。"""
    from ..services.building_service import normalize_building

    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")

    orders = order_service.list_orders(db, current=current) or []
    people: dict[tuple, dict] = {}
    buildings: dict[str, int] = {}

    for o in orders:
        b = normalize_building(o.dorm_building)
        if not b:
            continue
        buildings[b] = buildings.get(b, 0) + 1
        name = (o.customer_name or "").strip()
        room = str(o.dorm_room or "").strip()
        if name:
            key = (name, b, room)
            if key not in people:
                people[key] = {
                    "name": name,
                    "building": b,
                    "room": room,
                    "phone": o.customer_phone or "",
                }

    # 已登记学生（管理员可见全部，便于为新订单补全）
    if current[1] == "admin":
        for u in db.scalars(select(models.User).limit(500)).all():
            roles = {c.role for c in u.credentials}
            if "student" not in roles:
                continue
            b = normalize_building(u.dorm_building)
            key = ((u.name or "").strip(), b, str(u.dorm_room or "").strip())
            if key[0] and key not in people:
                people[key] = {
                    "name": key[0], "building": b, "room": key[2],
                    "phone": u.phone or "",
                }
                if b:
                    buildings.setdefault(b, 0)

    return {
        "buildings": sorted(buildings.keys(), key=lambda x: (-buildings[x], x)),
        "people": sorted(people.values(), key=lambda p: (p["building"], p["name"])),
    }


@router.get("/pending-rooms")
def pending_rooms(
    building: str,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """该楼栋当前待送的寝室清单（室内图据此高亮，订单推进到寝后自动消失）。"""
    from ..services.building_service import normalize_building, same_building

    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    uid, role = current

    if role == "station":
        user = db.get(models.User, uid)
        if user is None or not same_building(user.dorm_building, building):
            raise HTTPException(403, "只能查看自己负责楼栋的待送清单")

    target = normalize_building(building)
    rows = list(
        db.scalars(
            select(models.Order).where(
                models.Order.status.notin_(("delivered", "cancelled"))
            )
        ).all()
    )
    rooms = sorted({
        str(r.dorm_room).strip()
        for r in rows
        if str(r.dorm_room or "").strip() and same_building(r.dorm_building, target)
    })
    by_floor: dict[str, int] = {}
    for no in rooms:
        f = no[1] if len(no) == 4 and no[1].isdigit() else "?"
        by_floor[f] = by_floor.get(f, 0) + 1

    return {
        "building": target,
        "total": len(rooms),
        "rooms": rooms,
        "by_floor": by_floor,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


@router.get("/{order_id}")
def get_order(order_id: int, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    order = order_service.get_order(db, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_access_order(db, order, current):
        raise HTTPException(403, "无权访问该订单")
    has_anomaly = db.scalar(select(models.Anomaly.order_id).where(models.Anomaly.order_id == order_id)) is not None
    return order_service.to_dict(order, has_anomaly)


@router.patch("/{order_id}/status")
def update_status(
    order_id: int,
    payload: schemas.OrderStatusUpdate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] not in ("admin", *DELIVERY_ROLES):
        raise HTTPException(403, "学生不能推进订单状态")
    order = order_service.get_order(db, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if not order_access.can_write_order(db, order, current):
        raise HTTPException(403, "只能推进自己负责的订单")

    # 关键节点必须带照片：校外交接 / 到寝交付
    target_node = STATUS_TO_NODE.get(payload.status)
    if (
        target_node in PHOTO_REQUIRED_NODES
        and not payload.location_only
        and not (payload.photo_base64 or "").strip()
    ):
        label = NODE_LABELS.get(target_node, target_node)
        raise HTTPException(400, f"「{label}」必须上传现场照片才能推进")

    try:
        order = order_service.update_status(
            db,
            order_id,
            payload.status,
            courier_name=payload.courier_name,
            longitude=payload.longitude,
            latitude=payload.latitude,
            note=payload.note,
            location_only=payload.location_only,
            location_source=payload.location_source,
            indoor_building=payload.indoor_building,
            indoor_floor=payload.indoor_floor,
            indoor_room=payload.indoor_room,
        )
    except ValueError as e:
        raise HTTPException(404, str(e))

    node_type = STATUS_TO_NODE.get(payload.status)
    if node_type and not payload.location_only:
        if (payload.photo_base64 or "").strip():
            node = db.query(models.DeliveryNode).filter(
                models.DeliveryNode.order_id == order.id,
                models.DeliveryNode.node_type == node_type,
            ).order_by(models.DeliveryNode.id.desc()).first()
            if node is not None:
                try:
                    photo_service.save_node_photo(
                        db, order, node, payload.photo_base64, payload.photo_ext
                    )
                except ValueError as exc:
                    raise HTTPException(400, f"照片保存失败：{exc}")
        label = NODE_LABELS.get(node_type, payload.status)
        notification_service.notify_for_order(
            db,
            order,
            "配送进度更新",
            f"订单 {order.order_no} 当前状态：{label}",
            event_type="order_progress",
            variants={
                "admin": ("配送进度更新", f"订单 {order.order_no}（学生 {order.customer_name}）当前状态：{label}"),
                "driver": ("配送进度更新", f"你负责的订单 {order.order_no} 已推进至：{label}"),
                "student": ("配送进度更新", f"你的订单 {order.order_no} 当前状态：{label}"),
            },
            include_rider=True,
        )
    return order_service.to_dict(order)