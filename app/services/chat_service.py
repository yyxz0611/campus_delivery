"""私聊服务：管理员与骑手/学生的一对一沟通（消息中心「私聊」栏板的数据层）。

可见性：只有会话双方能看到会话与消息；
发起方：管理员可与任意骑手/学生开聊，骑手/学生只能与管理员开聊。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import models
from ..constants import DELIVERY_ROLES

# 配送侧角色：包含旧枚举 rider（历史数据里存在）与细分的 driver/station
DELIVERY_LIKE = ("rider",) + tuple(DELIVERY_ROLES)
ROLE_LABEL = {
    "admin": "管理员",
    "rider": "骑手",
    "driver": "配送车驾驶员",
    "station": "楼下站点人员",
    "student": "学生",
}


def _peer_of(thread: models.ChatThread, user_id: int) -> int:
    return thread.receiver_user_id if thread.initiator_user_id == user_id else thread.initiator_user_id


def _peer_brief(db: Session, peer_id: int) -> dict:
    user = db.get(models.User, peer_id)
    if user is None:
        return {"id": peer_id, "name": "未知用户", "role": ""}
    roles = [c.role for c in user.credentials]
    label = ROLE_LABEL
    role = next((label[r] for r in roles if r in label), "")
    return {"id": user.id, "name": user.name, "role": role, "phone": user.phone}


def list_threads(db: Session, user_id: int) -> list[dict]:
    """我参与的会话列表，按最后消息时间倒序。"""
    threads = list(
        db.scalars(
            select(models.ChatThread)
            .where(
                or_(
                    models.ChatThread.initiator_user_id == user_id,
                    models.ChatThread.receiver_user_id == user_id,
                )
            )
            .order_by(models.ChatThread.last_message_at.desc())
        ).all()
    )
    out = []
    for t in threads:
        last = db.scalar(
            select(models.ChatMessage)
            .where(models.ChatMessage.thread_id == t.id)
            .order_by(models.ChatMessage.created_at.desc())
            .limit(1)
        )
        unread = db.scalar(
            select(func.count(models.ChatMessage.id)).where(
                models.ChatMessage.thread_id == t.id,
                models.ChatMessage.sender_user_id != user_id,
                models.ChatMessage.read_at.is_(None),
            )
        )
        order_no = ""
        if t.order_id:
            order = db.get(models.Order, t.order_id)
            order_no = order.order_no if order else ""
        out.append(
            {
                "id": t.id,
                "peer": _peer_brief(db, _peer_of(t, user_id)),
                "order_id": t.order_id,
                "order_no": order_no,
                "last_message": last.content if last else "",
                "last_at": last.created_at.isoformat() if last else t.last_message_at.isoformat(),
                "unread": int(unread or 0),
            }
        )
    return out


def list_messages(db: Session, thread_id: int, user_id: int) -> list[dict]:
    """会话消息；读取时把对方发来的消息标记为已读。"""
    thread = db.get(models.ChatThread, thread_id)
    if thread is None:
        return []
    if user_id not in (thread.initiator_user_id, thread.receiver_user_id):
        return []
    rows = list(
        db.scalars(
            select(models.ChatMessage)
            .where(models.ChatMessage.thread_id == thread_id)
            .order_by(models.ChatMessage.created_at.asc())
        ).all()
    )
    for m in rows:
        if m.sender_user_id != user_id and m.read_at is None:
            m.read_at = datetime.now()
    db.commit()
    return [
        {
            "id": m.id,
            "sender_user_id": m.sender_user_id,
            "mine": m.sender_user_id == user_id,
            "content": m.content,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


def send_message(db: Session, thread_id: int, user_id: int, content: str) -> dict:
    """发送消息；非会话成员无权发送。"""
    thread = db.get(models.ChatThread, thread_id)
    if thread is None:
        return {}
    if user_id not in (thread.initiator_user_id, thread.receiver_user_id):
        return {}
    text = (content or "").strip()
    if not text:
        return {}
    msg = models.ChatMessage(thread_id=thread_id, sender_user_id=user_id, content=text)
    db.add(msg)
    thread.last_message_at = datetime.now()
    db.commit()
    db.refresh(msg)
    return {
        "id": msg.id,
        "sender_user_id": msg.sender_user_id,
        "mine": True,
        "content": msg.content,
        "created_at": msg.created_at.isoformat(),
    }


def start_thread(
    db: Session,
    initiator_id: int,
    initiator_role: str,
    receiver_id: int,
    order_id: int | None = None,
    content: str = "",
) -> dict:
    """发起会话：与对方已有线程则复用，否则新建，并发送首条消息。"""
    if receiver_id == initiator_id:
        return {}
    peer_role = ""
    peer = db.get(models.User, receiver_id)
    if peer is None:
        return {}
    for c in peer.credentials:
        peer_role = c.role
        break
    # 非管理员之间：只有订单相关（骑手 ↔ 该订单学生）才允许私聊
    if initiator_role != "admin" and peer_role != "admin":
        if not has_order_link(db, initiator_id, receiver_id):
            return {}
    thread = db.scalar(
        select(models.ChatThread)
        .where(
            or_(
                (models.ChatThread.initiator_user_id == initiator_id)
                & (models.ChatThread.receiver_user_id == receiver_id),
                (models.ChatThread.initiator_user_id == receiver_id)
                & (models.ChatThread.receiver_user_id == initiator_id),
            )
        )
        .order_by(models.ChatThread.last_message_at.desc())
        .limit(1)
    )
    if thread is None:
        thread = models.ChatThread(
            initiator_user_id=initiator_id, receiver_user_id=receiver_id, order_id=order_id
        )
        db.add(thread)
        db.commit()
        db.refresh(thread)
    if (content or "").strip():
        send_message(db, thread.id, initiator_id, content)
    return list_threads(db, initiator_id)[0] if list_threads(db, initiator_id) else {}


def list_contacts(db: Session, user_id: int, role: str) -> list[dict]:
    """可私聊的联系人：管理员置顶，其余按「与我相关的最近订单时间」倒序。

    相关性口径：
      - admin：全部配送侧与学生（admin 需要联系所有人）
      - driver/station：自己送过的订单对应的学生（订单 customer_phone == 学生 phone）
      - student：给自己送过单的骑手（订单 rider_user_id）
    每个条目附带 unread / thread_id，前端可直接点进去发消息。
    """
    label = ROLE_LABEL

    # --- 收集「相关订单时间」映射：peer_user_id -> (最近订单时间, 订单数, 最近订单号) ---
    def _bump(acc: dict, uid: int | None, dt, order_no: str) -> None:
        if uid is None or dt is None:
            return
        cur = acc.get(uid)
        if cur is None or (dt and dt > cur[0]):
            acc[uid] = (dt, (cur[1] if cur else 0) + 1, order_no)
        else:
            acc[uid] = (cur[0], cur[1] + 1, cur[2])

    related: dict[int, tuple] = {}
    if role == "admin":
        # admin：按「该联系人的最近订单」排序 —— 作为骑手时看他最近送的订单，作为学生时看最近下的订单
        for o in db.scalars(select(models.Order).order_by(models.Order.created_at.desc()).limit(500)).all():
            _bump(related, o.rider_user_id, o.created_at, o.order_no)
        # 学生侧：用手机号反查用户
        phones = {p for p in db.scalars(select(models.User.phone)).all() if p}
        for o in db.scalars(
            select(models.Order).where(models.Order.customer_phone != "").order_by(
                models.Order.created_at.desc()).limit(500)
        ).all():
            if o.customer_phone in phones:
                stu = db.scalar(select(models.User).where(models.User.phone == o.customer_phone))
                if stu:
                    _bump(related, stu.id, o.created_at, o.order_no)
    elif role in DELIVERY_LIKE:
        # 配送侧：我送过单的学生
        my_orders = db.scalars(
            select(models.Order).where(models.Order.rider_user_id == user_id)
            .order_by(models.Order.created_at.desc()).limit(300)
        ).all()
        if my_orders:
            phones = {o.customer_phone for o in my_orders if o.customer_phone}
            for phone in phones:
                stu = db.scalar(select(models.User).where(models.User.phone == phone))
                if stu is None:
                    continue
                hit = next((o for o in my_orders if o.customer_phone == phone), None)
                _bump(related, stu.id, hit.created_at if hit else None, hit.order_no if hit else "")
    else:
        # 学生：给我送过单的骑手
        my_orders = db.scalars(
            select(models.Order).where(models.Order.customer_phone == _my_phone(db, user_id))
            .order_by(models.Order.created_at.desc()).limit(300)
        ).all()
        for o in my_orders:
            _bump(related, o.rider_user_id, o.created_at, o.order_no)

    # --- 我参与的会话：peer -> (thread_id, unread, last_message, last_at) ---
    thread_info: dict[int, dict] = {}
    for t in db.scalars(
        select(models.ChatThread).where(
            or_(models.ChatThread.initiator_user_id == user_id,
                models.ChatThread.receiver_user_id == user_id)
        ).order_by(models.ChatThread.last_message_at.desc())
    ).all():
        peer = _peer_of(t, user_id)
        last = db.scalar(
            select(models.ChatMessage).where(models.ChatMessage.thread_id == t.id)
            .order_by(models.ChatMessage.created_at.desc()).limit(1)
        )
        unread = db.scalar(
            select(func.count(models.ChatMessage.id)).where(
                models.ChatMessage.thread_id == t.id,
                models.ChatMessage.sender_user_id != user_id,
                models.ChatMessage.read_at.is_(None),
            )
        )
        if peer not in thread_info:
            thread_info[peer] = {
                "thread_id": t.id,
                "unread": int(unread or 0),
                "last_message": last.content if last else "",
                "last_at": last.created_at.isoformat() if last else t.last_message_at.isoformat(),
            }

    # --- 我隐藏过的联系人：只在「之后没有新订单往来」时保持隐藏 ---
    hidden: dict[int, object] = {}
    for h in db.scalars(
        select(models.ChatContactHide).where(models.ChatContactHide.user_id == user_id)
    ).all():
        hidden[h.peer_id] = h.hidden_at

    # --- 组装联系人 ---
    out = []
    for u in db.scalars(select(models.User).order_by(models.User.name)).all():
        if u.id == user_id:
            continue
        roles = [c.role for c in u.credentials]
        is_admin = "admin" in roles
        if role == "admin":
            # 管理员视角 = 人员管理里的全部登记人员（含其他管理员），不做角色过滤
            pass
        else:
            if not is_admin:
                # 非管理员视角：只能看管理员 + 与自己订单相关的人
                if u.id not in related:
                    continue
            # 配送侧 ↔ 学生：只有存在订单关联时才允许（与 start_thread 口径一致）

        role_label = next((label[r] for r in roles if r in label), "")
        role_key = next((r for r in roles if r in label), "")
        info = thread_info.get(u.id, {})
        rel = related.get(u.id)

        # 被我隐藏过：若之后没有更新的订单往来，则跳过；有则自动恢复显示
        if u.id in hidden:
            hid_at = hidden[u.id]
            newer_order = bool(rel and rel[0] and hid_at and rel[0] > hid_at)
            if not newer_order:
                continue
        out.append({
            "id": u.id,
            "name": u.name,
            "role": role_label,
            "role_key": role_key,
            "phone": u.phone,
            "pinned": is_admin,                      # 管理员置顶
            "order_count": rel[1] if rel else 0,
            "last_order_at": rel[0].isoformat() if rel and rel[0] else None,
            "last_order_no": rel[2] if rel else "",
            "thread_id": info.get("thread_id"),
            "unread": info.get("unread", 0),
            "last_message": info.get("last_message", ""),
            "last_at": info.get("last_at"),
        })

    # 排序：置顶 → 最近订单时间倒序 → 有会话的次之 → 最近消息倒序 → 姓名
    def _ts(v):
        if not v:
            return 0.0
        try:
            return datetime.fromisoformat(v).timestamp()
        except Exception:
            return 0.0

    out.sort(key=lambda c: (
        0 if c["pinned"] else 1,
        0 if c["last_order_at"] else 1,
        -_ts(c["last_order_at"]),
        0 if c["thread_id"] else 1,
        -_ts(c["last_at"]),
        c["name"],
    ))
    return out


def has_order_link(db: Session, a_id: int, b_id: int) -> bool:
    """a、b 之间是否存在订单关联（骑手 ↔ 该订单的学生）。

    学生侧没有 user 外键（Order 只存 customer_phone），用手机号匹配。
    """
    ua, ub = db.get(models.User, a_id), db.get(models.User, b_id)
    if ua is None or ub is None:
        return False
    ra = {c.role for c in ua.credentials}
    rb = {c.role for c in ub.credentials}
    a_is_rider = bool(ra & set(DELIVERY_LIKE))
    b_is_rider = bool(rb & set(DELIVERY_LIKE))
    a_is_stu = "student" in ra
    b_is_stu = "student" in rb
    if a_is_rider and b_is_stu:
        return db.scalar(
            select(models.Order).where(
                models.Order.rider_user_id == a_id,
                models.Order.customer_phone == ub.phone,
            ).limit(1)
        ) is not None
    if b_is_rider and a_is_stu:
        return db.scalar(
            select(models.Order).where(
                models.Order.rider_user_id == b_id,
                models.Order.customer_phone == ua.phone,
            ).limit(1)
        ) is not None
    return False


def _my_phone(db: Session, user_id: int) -> str:
    u = db.get(models.User, user_id)
    return u.phone if u else ""


def hide_contact(db: Session, user_id: int, peer_id: int) -> bool:
    """从我的联系人列表里移除某对象（只是隐藏，不影响历史消息）。"""
    if user_id == peer_id:
        return False
    if db.get(models.User, peer_id) is None:
        return False
    exists = db.scalar(
        select(models.ChatContactHide).where(
            models.ChatContactHide.user_id == user_id,
            models.ChatContactHide.peer_id == peer_id,
        )
    )
    if exists is None:
        db.add(models.ChatContactHide(user_id=user_id, peer_id=peer_id))
        db.commit()
    return True


def restore_contact(db: Session, user_id: int, peer_id: int) -> bool:
    """撤销隐藏（手动恢复联系人）。"""
    row = db.scalar(
        select(models.ChatContactHide).where(
            models.ChatContactHide.user_id == user_id,
            models.ChatContactHide.peer_id == peer_id,
        )
    )
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def send_system_chat(
    db: Session, sender_id: int, receiver_id: int, content: str, order_id: int | None = None
) -> dict:
    """系统/管理员主动发一条私聊（异常处置「联系骑手/反馈学生」复用）。

    与 start_thread 的区别：允许管理员之间、且不校验角色，
    由调用方（管理员操作）保证业务合法性。
    """
    text = (content or "").strip()
    if not text or sender_id == receiver_id:
        return {}
    thread = start_thread(db, sender_id, "admin", receiver_id, order_id, "")
    if not thread or not thread.get("id"):
        # start_thread 可能因角色规则拒绝；这里兜底直接建线程
        thread = db.scalar(
            select(models.ChatThread).where(
                or_(
                    (models.ChatThread.initiator_user_id == sender_id)
                    & (models.ChatThread.receiver_user_id == receiver_id),
                    (models.ChatThread.initiator_user_id == receiver_id)
                    & (models.ChatThread.receiver_user_id == sender_id),
                )
            )
        )
        if thread is None:
            thread = models.ChatThread(
                initiator_user_id=sender_id, receiver_user_id=receiver_id, order_id=order_id
            )
            db.add(thread)
            db.commit()
            db.refresh(thread)
        msg = send_message(db, thread.id, sender_id, text)
        return msg
    msg = send_message(db, thread["id"], sender_id, text)
    return msg
