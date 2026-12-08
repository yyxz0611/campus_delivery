"""订单服务：创建、批量导入、状态流转（自动生成轨迹节点）、查询。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
DORM_DELIVERY_SLA_MINUTES = 30  # 到楼下站点后必须在此时间内送到寝

from ..constants import DELIVERY_ROLES, ORDER_STATUS_FLOW, STATUS_TO_NODE
from .building_service import normalize_building, same_building
from .risk_service import assess_risk


def create_order(db: Session, payload: schemas.OrderCreate, rider_user_id: int | None = None) -> models.Order:
    data = payload.model_dump()
    data["dorm_building"] = normalize_building(data.get("dorm_building"))
    # 订单来源统一为手动录入（OCR 自动录入已不在规划内，图片只用于轨迹留痕与质量审核）
    data["source"] = "manual"
    if rider_user_id is not None:
        data["rider_user_id"] = rider_user_id
    order = models.Order(**data)
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def batch_create(db: Session, payloads: list[schemas.OrderCreate], rider_user_id: int | None = None) -> list[models.Order]:
    orders = []
    for p in payloads:
        data = p.model_dump()
        data["dorm_building"] = normalize_building(data.get("dorm_building"))
        data["source"] = "manual"
        if rider_user_id is not None:
            data["rider_user_id"] = rider_user_id
        orders.append(models.Order(**data))
    db.add_all(orders)
    db.commit()
    for o in orders:
        db.refresh(o)
    return orders


def get_order(db: Session, order_id: int) -> models.Order | None:
    return db.get(models.Order, order_id)


def get_order_by_no(db: Session, order_no: str) -> models.Order | None:
    return db.scalar(select(models.Order).where(models.Order.order_no == order_no))


def list_orders(db: Session, status: str | None = None, keyword: str | None = None, current: tuple[int, str] | None = None) -> list[models.Order]:
    stmt = select(models.Order).order_by(models.Order.created_at.desc())
    if status:
        stmt = stmt.where(models.Order.status == status)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            (models.Order.order_no.like(like))
            | (models.Order.customer_name.like(like))
            | (models.Order.dorm_building.like(like))
            | (models.Order.dorm_room.like(like))
            | (models.Order.customer_phone.like(like))
            | (models.Order.vendor_name.like(like))
        )
    if current:
        uid, role = current
        if role in DELIVERY_ROLES:
            user = db.get(models.User, uid)
            mine = models.Order.rider_user_id == uid
            if role == "driver":
                # 运输车师傅：只看自己这一车（vehicle_trips.order_ids）的订单
                trip_ids: set[int] = set()
                if user is not None and user.name:
                    trips = db.scalars(
                        select(models.VehicleTrip).where(
                            models.VehicleTrip.driver_name == user.name
                        )
                    ).all()
                    for t in trips:
                        for oid in (t.order_ids or []):
                            try:
                                trip_ids.add(int(oid))
                            except (TypeError, ValueError):
                                continue
                cond = mine
                if trip_ids:
                    cond = cond | models.Order.id.in_(trip_ids)
                stmt = stmt.where(cond)
            else:
                # 楼下站点人员：只看自己负责楼栋的订单（负责楼栋在个人中心绑定）
                cond = mine
                if user is not None and user.dorm_building:
                    cond = cond | (models.Order.dorm_building == user.dorm_building)
                stmt = stmt.where(cond)
        elif role == "student":
            user = db.get(models.User, uid)
            if user and user.dorm_building and user.dorm_room and user.name:
                stmt = stmt.where(
                    models.Order.dorm_room == user.dorm_room,
                    models.Order.customer_name == user.name,
                )
                rows = list(db.scalars(stmt).all())
                return [o for o in rows if same_building(o.dorm_building, user.dorm_building)]
            else:
                return []
    return list(db.scalars(stmt).all())


def _upsert_status(db: Session, order: models.Order, status: str) -> None:
    """确保状态只前进不倒退。"""
    if status == "arrived_site" and order.expected_delivery_at is None:
        # 限时送到寝：到站即开始计时（超时由 check_timeouts 判定）
        order.expected_delivery_at = datetime.now() + timedelta(minutes=DORM_DELIVERY_SLA_MINUTES)
    flow = ORDER_STATUS_FLOW
    cur_idx = flow.index(order.status) if order.status in flow else -1
    new_idx = flow.index(status) if status in flow else cur_idx
    if new_idx >= cur_idx:
        order.status = status


def update_status(
    db: Session,
    order_id: int,
    status: str,
    courier_name: str = "",
    longitude: float | None = None,
    latitude: float | None = None,
    note: str = "",
    vehicle_id: str = "",
    location_only: bool = False,
    location_source: str = "manual",
    indoor_building: str = "",
    indoor_floor: str = "",
    indoor_room: str = "",
) -> models.Order:
    order = get_order(db, order_id)
    if order is None:
        raise ValueError(f"订单 {order_id} 不存在")

    _upsert_status(db, order, status)

    # 骑手上报 GPS：更新订单实时位置
    if longitude is not None and latitude is not None:
        order.longitude = longitude
        order.latitude = latitude

    # 仅上报位置：只刷新坐标，不推进状态、不写轨迹节点
    if location_only:
        db.commit()
        db.refresh(order)
        return order

    # 状态流转自动生成轨迹节点
    node_type = STATUS_TO_NODE.get(status)
    if node_type:
        node_lon, node_lat = longitude, latitude
        indoor_note = ""
        if indoor_building:
            # 室内定位：楼道内 GPS 失效，改用楼栋坐标 + 楼层/寝室描述
            from .dispatch_service import _coords

            node_lon, node_lat = _coords(indoor_building)
            indoor_note = "室内定位：" + " ".join(
                x for x in [indoor_building, indoor_floor, indoor_room] if x
            )
        db.add(
            models.DeliveryNode(
                order_id=order.id,
                node_type=node_type,
                occurred_at=datetime.now(),
                longitude=node_lon,
                latitude=node_lat,
                courier_name=courier_name,
                vehicle_id=vehicle_id,
                location_source=location_source,
                note=(note + (" · " + indoor_note if indoor_note else "")),
            )
        )

        if status == "delivered":
            order.delivered_at = datetime.now()

    db.commit()
    db.refresh(order)

    # 关键节点缺证检查与风险预警：不阻断流程，只记录并定向通知管理员
    from . import risk_monitor_service
    risk_monitor_service.check_order_risk(db, order)

    return order


def to_dict(order: models.Order, has_anomaly: bool = False) -> dict:
    return {
        "id": order.id,
        "order_no": order.order_no,
        "customer_name": order.customer_name,
        "dorm_building": order.dorm_building,
        "dorm_room": order.dorm_room,
        "vendor_name": order.vendor_name,
        "food_items": order.food_items,
        "status": order.status,
        "source": order.source,
        "longitude": order.longitude,
        "latitude": order.latitude,
        "rider_user_id": order.rider_user_id,
        "created_at": order.created_at.isoformat(),
        "expected_delivery_at": order.expected_delivery_at.isoformat() if order.expected_delivery_at else None,
        "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
        "risk": assess_risk(order, has_anomaly),
    }