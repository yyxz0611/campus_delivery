"""订单归属校验（鉴权收口）：管理员全通、骑手按 rider_user_id、学生按楼栋归一 + 寝室号 + 姓名。

被路由层与 Agent 工具层共用，避免同一套权限规则散落多处。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .. import models
from .building_service import same_building


def can_access_order(db: Session, order: models.Order, current: tuple[int, str] | None) -> bool:
    """只读访问权限（查订单、查轨迹、查照片）。"""
    if current is None:
        return False
    uid, role = current
    if role == "admin":
        return True
    if role == "rider":
        return order.rider_user_id == uid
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
    if role == "rider":
        return order.rider_user_id == uid
    return False