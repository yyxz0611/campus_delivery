"""通知服务：持久化到数据库 + Redis 实时推送。

可见性模型：
- 管理员：全部可见
- 骑手：只可见与自己负责订单相关的消息，或定向给自己的消息
- 学生：只可见自己订单的轨迹 / 异常 / 补偿类消息，屏蔽照片审核类消息
- 未登录：只可见真正的全局广播（既无角色也无定向）

同一业务事件支持按角色输出不同文案（variants），例如订单录入：
管理员看订单号 + 学生姓名 + 骑手，学生看骑手名字 + 自己的订单，骑手看自己的订单。
已读 / 删除状态按用户独立存储（NotificationUserState）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..constants import DELIVERY_ROLES
from ..redis_client import redis_client
from .building_service import same_building

CHANNEL = "notifications"


def subscribe(db: Session, order_id: int | None, channel: str, contact: str) -> models.NotificationSubscription:
    sub = models.NotificationSubscription(order_id=order_id, channel=channel, contact=contact)
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


def list_subscriptions(db: Session, order_id: int | None = None) -> list[models.NotificationSubscription]:
    stmt = select(models.NotificationSubscription).where(models.NotificationSubscription.active.is_(True))
    if order_id is not None:
        stmt = stmt.where(models.NotificationSubscription.order_id == order_id)
    return list(db.scalars(stmt).all())


def notify(
    db: Session,
    order_id: int | None,
    title: str,
    content: str,
    channel: str = "app_push",
    target_role: str | None = None,
    target_user_id: int | None = None,
    event_type: str = "system",
) -> dict:
    n = models.Notification(
        order_id=order_id,
        title=title,
        content=content,
        target_role=target_role,
        target_user_id=target_user_id,
        event_type=event_type,
    )
    db.add(n)
    db.commit()
    db.refresh(n)
    payload = {
        "id": n.id,
        "order_id": order_id,
        "title": title,
        "content": content,
        "target_role": target_role,
        "target_user_id": target_user_id,
        "event_type": event_type,
        "ts": n.created_at.isoformat(),
    }
    redis_client.push(CHANNEL, payload)
    return payload


def _find_student_user(db: Session, order: models.Order) -> models.User | None:
    if not order.dorm_building or not order.dorm_room or not order.customer_name:
        return None
    candidates = list(
        db.scalars(
            select(models.User).where(
                models.User.dorm_room == order.dorm_room,
                models.User.name == order.customer_name,
            )
        )
    )
    return next((u for u in candidates if same_building(u.dorm_building, order.dorm_building)), None)


def notify_for_order(
    db: Session,
    order: models.Order,
    title: str,
    content: str,
    *,
    event_type: str = "order_progress",
    variants: dict[str, tuple[str, str]] | None = None,
    include_rider: bool = False,
) -> None:
    """订单相关通知：学生（精确到人）、管理员（全体），可选骑手（精确到人）。

    variants 按角色给出不同文案，形如 {"admin": (标题, 正文), "driver": (...), "student": (...)}；
    未提供的角色用默认 title/content。找不到对应学生 / 骑手时不再广播，避免无关身份收到他人订单消息。
    """
    variants = variants or {}

    student = _find_student_user(db, order)
    if student:
        t, c = variants.get("student", (title, content))
        notify(db, order.id, t, c, target_user_id=student.id, event_type=event_type)

    t, c = variants.get("admin", (title, content))
    notify(db, order.id, t, c, target_role="admin", event_type=event_type)

    if include_rider and order.rider_user_id:
        t, c = variants.get("driver", (title, content))
        notify(db, order.id, t, c, target_user_id=order.rider_user_id, event_type=event_type)


def notify_for_rider(
    db: Session,
    order: models.Order,
    title: str,
    content: str,
    *,
    event_type: str = "anomaly_handling",
) -> None:
    """定向通知订单关联骑手（精确到 user）；订单未指派骑手时不发，避免全体骑手收到无关消息。"""
    if order.rider_user_id:
        notify(db, order.id, title, content, target_user_id=order.rider_user_id, event_type=event_type)


def _order_belongs_to_student(db: Session, order: models.Order, user_id: int) -> bool:
    user = db.get(models.User, user_id)
    if user is None:
        return False
    return (
        same_building(user.dorm_building, order.dorm_building)
        and user.dorm_room == order.dorm_room
        and user.name == order.customer_name
    )


def _is_visible(db: Session, n: models.Notification, role: str | None, user_id: int | None) -> bool:
    """统一可见性判定。

    管理员全见；骑手只见发给自己的消息或针对自己订单的骑手角色广播；
    学生只见发给自己的消息或针对自己订单的学生角色广播，且屏蔽照片审核类消息。
    """
    if role == "admin":
        return True
    if not role or not user_id:
        return n.target_role is None and n.target_user_id is None

    if n.target_user_id == user_id:
        return True

    order = db.get(models.Order, n.order_id) if n.order_id else None

    if role in DELIVERY_ROLES:
        if n.target_role not in DELIVERY_ROLES:
            return False
        return order is not None and order.rider_user_id == user_id

    if role == "student":
        if n.event_type == "photo_audit":
            return False
        if n.target_role != "student":
            return False
        return order is not None and _order_belongs_to_student(db, order, user_id)

    return False


def _to_dict(n: models.Notification, is_read: bool = False) -> dict:
    return {
        "id": n.id,
        "order_id": n.order_id,
        "title": n.title,
        "content": n.content,
        "target_role": n.target_role,
        "target_user_id": n.target_user_id,
        "event_type": n.event_type,
        "ts": n.created_at.isoformat(),
        "is_read": is_read,
    }


def history(db: Session, limit: int = 50, role: str | None = None, user_id: int | None = None) -> list[dict]:
    """按身份过滤可见通知，按时间倒序返回（先过滤后截断），附带当前用户的已读状态。"""
    rows = list(
        db.scalars(
            select(models.Notification).order_by(models.Notification.created_at.desc())
        ).all()
    )

    result: list[dict] = []
    for n in rows:
        if not _is_visible(db, n, role, user_id):
            continue

        is_read = False
        is_deleted = False
        if user_id:
            state = db.scalar(
                select(models.NotificationUserState).where(
                    models.NotificationUserState.notification_id == n.id,
                    models.NotificationUserState.user_id == user_id,
                )
            )
            if state:
                is_read = state.is_read
                is_deleted = state.is_deleted
        if is_deleted:
            continue
        result.append(_to_dict(n, is_read))
        if len(result) >= limit:
            break
    return result


def unread_count(db: Session, role: str | None = None, user_id: int | None = None) -> int:
    """统计当前用户全部可见、未删除且未读的通知数（不受 history 的 limit 截断影响）。"""
    rows = list(db.scalars(select(models.Notification)).all())
    count = 0
    for n in rows:
        if not _is_visible(db, n, role, user_id):
            continue
        if user_id:
            state = db.scalar(
                select(models.NotificationUserState).where(
                    models.NotificationUserState.notification_id == n.id,
                    models.NotificationUserState.user_id == user_id,
                )
            )
            if state and (state.is_read or state.is_deleted):
                continue
        count += 1
    return count


def _get_or_create_state(db: Session, notification_id: int, user_id: int) -> models.NotificationUserState:
    state = db.scalar(
        select(models.NotificationUserState).where(
            models.NotificationUserState.notification_id == notification_id,
            models.NotificationUserState.user_id == user_id,
        )
    )
    if state is None:
        state = models.NotificationUserState(notification_id=notification_id, user_id=user_id)
        db.add(state)
    return state


def mark_read(db: Session, notification_id: int, user_id: int) -> None:
    state = _get_or_create_state(db, notification_id, user_id)
    state.is_read = True
    state.read_at = datetime.now()
    db.commit()


def mark_all_read(db: Session, user_id: int, role: str | None = None) -> int:
    """标记当前用户所有可见通知为已读，返回标记条数。"""
    rows = list(db.scalars(select(models.Notification)).all())
    count = 0
    for n in rows:
        if not _is_visible(db, n, role, user_id):
            continue
        state = _get_or_create_state(db, n.id, user_id)
        if not state.is_read:
            state.is_read = True
            state.read_at = datetime.now()
            count += 1
    db.commit()
    return count


def delete_notification(db: Session, notification_id: int, user_id: int) -> None:
    state = _get_or_create_state(db, notification_id, user_id)
    state.is_deleted = True
    db.commit()