"""订单归属校验（鉴权收口）：管理员全通、骑手按 rider_user_id、学生按楼栋归一 + 寝室号 + 姓名。

被路由层与 Agent 工具层共用，避免同一套权限规则散落多处。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..constants import DELIVERY_ROLES
from .building_service import same_building


def can_access_order(db: Session, order: models.Order, current: tuple[int, str] | None) -> bool:
    """只读访问权限（查订单、查轨迹、查照片）。"""
    if current is None:
        return False
    uid, role = current
    if role == "admin":
        return True
    if role in DELIVERY_ROLES:
        return _delivery_can_touch(db, order, uid, role)
    if role == "student":
        user = db.get(models.User, uid)
        if user is None:
            return False
        return (
            same_building(user.dorm_building, order.dorm_building)
            and user.dorm_room == order.dorm_room
            and user.name == order.customer_name
        )
    return False


def can_write_order(db: Session, order: models.Order, current: tuple[int, str] | None) -> bool:
    """写操作权限（推进状态、补录轨迹、上传照片）：学生只读，骑手仅本人订单，管理员全通。"""
    if current is None:
        return False
    uid, role = current
    if role == "admin":
        return True
    if role in DELIVERY_ROLES:
        return _delivery_can_touch(db, order, uid, role)
    return False


def _delivery_can_touch(db: Session, order: models.Order, uid: int, role: str) -> bool:
    """配送侧能否看/操作这一单。

    · 自己负责的单 -> 可以
    · 运输车师傅：该单在自己任一车次的 order_ids 里 -> 可以（车上的货要能推进）
    · 楼下站点人员：该单在本人负责楼栋，或已进站点待送 -> 可以（要送上楼）
    """
    if order.rider_user_id == uid:
        return True
    user = db.get(models.User, uid)
    if user is None:
        return False
    if role == "driver":
        if not user.name:
            return False
        trips = db.scalars(
            select(models.VehicleTrip).where(models.VehicleTrip.driver_name == user.name)
        ).all()
        for t in trips:
            if order.id in (t.order_ids or []):
                return True
        return False
    # station：只负责自己的楼栋
    if user.dorm_building and same_building(user.dorm_building, order.dorm_building):
        return True
    return False