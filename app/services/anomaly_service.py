"""异常应急处理：上报 -> 定位配送环节 -> 核查 -> 超时补偿 -> 闭环解决。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import anomaly_case_service, chat_service
from .. import models, schemas
from ..config import settings
from ..constants import ANOMALY_STATUS, ANOMALY_TYPES, NODE_LABELS, NODE_TYPES, ORDER_LABELS
from . import notification_service, tracking_service
from .building_service import same_building


def report_anomaly(
    db: Session,
    payload: schemas.AnomalyCreate,
    reported_by_user_id: int | None = None,
    reported_role: str = "",
) -> models.Anomaly:
    order = db.get(models.Order, payload.order_id)
    if order is None:
        raise ValueError(f"订单 {payload.order_id} 不存在")

    reporter = payload.reported_by or ""
    anomaly = models.Anomaly(
        order_id=payload.order_id,
        anomaly_type=payload.anomaly_type,
        reported_at=datetime.now(),
        reported_by=reporter,
        reported_by_user_id=reported_by_user_id,
        reported_role=reported_role,
        description=payload.description,
        status="pending",
        handle_log=[
            {
                "action": "上报异常",
                "operator": reporter or "用餐人",
                "detail": f"提出{ANOMALY_TYPES.get(payload.anomaly_type, payload.anomaly_type)}",
                "ts": datetime.now().isoformat(),
            }
        ],
    )
    db.add(anomaly)
    order.status = "abnormal"
    db.commit()
    anomaly = anomaly_case_service.init_case(db, anomaly)
    db.refresh(anomaly)

    notification_service.notify_for_order(
        db,
        order,
        "异常上报",
        f"订单 {order.order_no} 已被上报异常（上报人：{reporter or '用餐人'}），等待相关负责人核查",
        event_type="anomaly_report",
        variants={
            "admin": (
                "异常上报",
                f"订单 {order.order_no}（学生 {order.customer_name}）已被上报异常（上报人：{reporter or '用餐人'}）。原因：{payload.description or '未填写'}",
            ),
            "student": (
                "异常上报",
                f"你的订单 {order.order_no} 已上报异常（{reporter or '用餐人'}反馈）。原因：{payload.description or '未填写'}",
            ),
        },
    )
    return anomaly


def locate_anomaly(
    db: Session,
    anomaly_id: int,
    node_type: str = "",
    custom: str = "",
) -> models.Anomaly:
    """管理员手动指定问题出在哪个配送环节。

    node_type 取 NODE_TYPES 之一，或 "other"（此时用 custom 说明具体情况）。
    不再由系统按轨迹自动推断——问题环节必须由人看轨迹后判断。
    """
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise ValueError("异常不存在")

    nt = (node_type or "").strip()
    if not nt:
        raise ValueError("请选择问题环节")
    if nt != "other" and nt not in NODE_TYPES:
        raise ValueError("未知的问题环节")
    if nt == "other" and not (custom or "").strip():
        raise ValueError("选择「其他」时请填写具体环节")

    anomaly.located_node_type = nt
    anomaly.located_custom = (custom or "").strip()[:64] if nt == "other" else ""
    anomaly.status = "located"

    label = NODE_LABELS.get(nt, nt)
    if nt == "other":
        label = "其他（%s）" % anomaly.located_custom

    anomaly.handle_log.append({
        "action": "定位环节",
        "operator": "管理员",
        "detail": "问题定位在「%s」环节" % label,
        "ts": datetime.now().isoformat(),
    })
    db.commit()
    db.refresh(anomaly)

    order = db.get(models.Order, anomaly.order_id)
    if order:
        try:
            notification_service.notify_for_rider(
                db, order, "异常核查",
                "订单 %s 异常已定位在「%s」环节，请核实该环节情况" % (order.order_no, label),
            )
        except Exception:
            pass
    return anomaly


def add_handle_log(db: Session, anomaly_id: int, action: str, operator: str, detail: str) -> models.Anomaly:
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise ValueError("异常不存在")
    anomaly.handle_log.append(
        {"action": action, "operator": operator, "detail": detail, "ts": datetime.now().isoformat()}
    )
    if action == "核实中":
        anomaly.status = "investigating"
    db.commit()
    db.refresh(anomaly)

    order = db.get(models.Order, anomaly.order_id)
    if order:
        if action == "联系骑手":
            notification_service.notify_for_rider(db, order, "联系骑手", detail or f"订单 {order.order_no} 异常需核实")
            _chat_to_rider(db, order, detail or "订单异常，请核实该环节配送情况")
        elif action == "反馈学生":
            notification_service.notify_for_order(
                db,
                order,
                "处理反馈",
                detail or f"订单 {order.order_no} 异常处理结果已反馈",
                event_type="anomaly_handling",
                variants={
                    "admin": (
                        "处理反馈",
                        f"订单 {order.order_no}（学生 {order.customer_name}）处理反馈：{detail or '异常处理结果已反馈'}",
                    ),
                    "student": ("处理反馈", f"你的订单 {order.order_no} 处理结果：{detail or '异常处理结果已反馈'}"),
                },
            )
            _chat_to_student(db, order, detail or "异常处理结果已反馈")
    return anomaly


def _chat_to_rider(db: Session, order: models.Order, text: str) -> None:
    """把沟通内容同时写进与骑手的私聊会话（失败不影响处置流程）。"""
    if not order.rider_user_id:
        return
    admin = _admin_user(db)
    if admin is None or admin.id == order.rider_user_id:
        return
    try:
        chat_service.send_system_chat(
            db, admin.id, order.rider_user_id,
            f"[异常处置 · 订单 {order.order_no}] {text}", order.id,
        )
    except Exception:
        pass


def _chat_to_student(db: Session, order: models.Order, text: str) -> None:
    """把反馈内容同时写进与学生的私聊会话。"""
    stu = notification_service._find_student_user(db, order)
    if stu is None:
        return
    admin = _admin_user(db)
    if admin is None or admin.id == stu.id:
        return
    try:
        chat_service.send_system_chat(
            db, admin.id, stu.id,
            f"[异常处置 · 订单 {order.order_no}] {text}", order.id,
        )
    except Exception:
        pass


def _admin_user(db: Session):
    """取一个管理员账号作为沟通发起方。"""
    rows = list(db.scalars(select(models.User).limit(200)).all())
    for u in rows:
        if any(c.role == "admin" for c in u.credentials):
            return u
    return None


def compensate(db: Session, anomaly_id: int, amount: float | None = None) -> models.Anomaly:
    """超时无进度 -> 给予补偿 + 退款/反馈解决方式，自动入账到学生虚拟余额。"""
    from . import balance_service

    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise ValueError("异常不存在")
    order = db.get(models.Order, anomaly.order_id)

    if anomaly.compensation_granted:
        raise ValueError("该异常已补偿（%.2f 元），不能重复补偿" % (anomaly.compensation_amount or 0))
    anomaly.compensation_granted = True
    anomaly.compensation_amount = amount if amount is not None else settings.compensation_amount
    anomaly.resolution = f"给予用餐人 {anomaly.compensation_amount} 元补偿，并原路退款；已反馈用户处理结果"
    anomaly.status = "compensated"
    anomaly.handle_log.append(
        {
            "action": "触发补偿",
            "operator": "系统",
            "detail": anomaly.resolution,
            "ts": datetime.now().isoformat(),
        }
    )
    db.commit()
    db.refresh(anomaly)

    student = notification_service._find_student_user(db, order)
    if student:
        try:
            balance_service.compensate(
                db, student.id, order.id, anomaly.compensation_amount,
                f"订单 {order.order_no} 异常补偿",
            )
        except ValueError:
            pass

    notification_service.notify_for_order(
        db,
        order,
        "补偿通知",
        f"订单 {order.order_no} 处理超时，已补偿 {anomaly.compensation_amount} 元并退款",
        event_type="compensation",
        variants={
            "admin": (
                "补偿通知",
                f"订单 {order.order_no}（学生 {order.customer_name}）处理超时，已补偿 {anomaly.compensation_amount} 元并退款",
            ),
            "student": ("补偿通知", f"你的订单 {order.order_no} 已补偿 {anomaly.compensation_amount} 元并退款"),
        },
    )
    return anomaly



def settle(
    db: Session,
    anomaly_id: int,
    *,
    amount: float,
    target_user_id: int | None = None,
    penalty_user_id: int | None = None,
    note: str = "",
) -> models.Anomaly:
    """协商结算：给受损方补偿、扣责任方罚金，通知相关三方并写入私聊。

    幂等：已结算过的异常再次调用会抛 ValueError，避免连点重复赔付。
    """
    from . import balance_service, chat_service

    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise ValueError("异常不存在")
    if anomaly.compensation_granted:
        raise ValueError("该异常已结算（%.2f 元），不能重复补偿" % (anomaly.compensation_amount or 0))

    amount = round(float(amount or 0), 2)
    if amount <= 0:
        raise ValueError("结算金额必须大于 0")
    if amount > 500:
        raise ValueError("结算金额超过 500 元，请人工复核后再操作")

    order = db.get(models.Order, anomaly.order_id)
    order_no = order.order_no if order else str(anomaly.order_id)

    target = db.get(models.User, target_user_id) if target_user_id else None
    if target is None and order is not None:
        target = notification_service._find_student_user(db, order)
    penalty = db.get(models.User, penalty_user_id) if penalty_user_id else None

    # ---- 落账 ----
    if target is not None:
        try:
            balance_service.compensate(db, target.id, order.id if order else None, amount,
                                       "订单 %s 异常补偿" % order_no)
        except ValueError:
            pass
    if penalty is not None:
        try:
            balance_service._apply(db, penalty.id, order.id if order else None,
                                   "penalty", -abs(amount),
                                   "订单 %s 异常责任扣款" % order_no)
        except ValueError:
            pass

    # ---- 状态与证据 ----
    parts = []
    if target is not None:
        parts.append("补偿 %s %.2f 元" % (target.name, amount))
    if penalty is not None:
        parts.append("扣罚 %s %.2f 元" % (penalty.name, amount))
    summary = "；".join(parts) if parts else "结算 %.2f 元" % amount
    if note:
        summary += "（%s）" % note

    anomaly.compensation_granted = True
    anomaly.compensation_amount = amount
    anomaly.resolution = summary
    anomaly.handle_log.append({
        "action": "协商结算",
        "operator": "管理员",
        "detail": summary,
        "ts": datetime.now().isoformat(),
    })
    ev = list(anomaly.evidence or [])
    ev.append({
        "kind": "settlement",
        "note": summary,
        "at": datetime.now().isoformat(timespec="seconds"),
        "by": "管理员",
        "amount": amount,
        "target": target.name if target else "",
        "penalty": penalty.name if penalty else "",
    })
    anomaly.evidence = ev
    db.commit()
    db.refresh(anomaly)

    # ---- 通知（系统通知 + 私聊）----
    try:
        notification_service.notify_for_order(
            db, order, "异常结算通知",
            "订单 %s 已完成结算：%s" % (order_no, summary),
            event_type="compensation",
        )
    except Exception:
        pass

    admin = _admin_user(db)
    sender_id = admin.id if admin else (target.id if target else 0)
    for who, text in (
        (target, "订单 %s：已向你补偿 %.2f 元。%s" % (order_no, amount, note)),
        (penalty, "订单 %s：经核查认定责任在贵方，已扣除 %.2f 元。%s" % (order_no, amount, note)),
    ):
        if who is None or not sender_id:
            continue
        try:
            chat_service.send_system_chat(
                db, sender_id, who.id,
                "[异常结算 · %s]" % order_no + chr(10) + text.strip(),
                order_id=order.id if order else None,
            )
        except Exception:
            pass

    return anomaly


def resolve(db: Session, anomaly_id: int, resolution: str = "") -> models.Anomaly:
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise ValueError("异常不存在")
    anomaly.resolution = resolution or anomaly.resolution
    anomaly.status = "resolved"
    anomaly.handle_log.append(
        {"action": "闭环解决", "operator": "负责人", "detail": anomaly.resolution, "ts": datetime.now().isoformat()}
    )
    db.commit()
    db.refresh(anomaly)

    order = db.get(models.Order, anomaly.order_id)
    if order:
        notification_service.notify_for_order(
            db,
            order,
            "异常已解决",
            anomaly.resolution or f"订单 {order.order_no} 异常已闭环解决",
            event_type="anomaly_handling",
            variants={
                "admin": (
                    "异常已解决",
                    f"订单 {order.order_no}（学生 {order.customer_name}）异常已闭环解决：{anomaly.resolution or ''}",
                ),
                "student": ("异常已解决", f"你的订单 {order.order_no} 异常已解决：{anomaly.resolution or '已为你处理完成'}"),
            },
        )
    return anomaly


def check_timeouts(db: Session) -> list[models.Anomaly]:
    """扫描超过阈值仍无进度的异常，自动补偿。"""
    now = datetime.now()
    timeout_ms = settings.anomaly_timeout_seconds * 1000
    rows = db.scalars(
        select(models.Anomaly).where(models.Anomaly.status.in_(["pending", "investigating"]))
    ).all()
    triggered = []
    for a in rows:
        elapsed_ms = (now - a.reported_at).total_seconds() * 1000
        if elapsed_ms >= timeout_ms and not a.compensation_granted:
            compensate(db, a.id)
            triggered.append(a)
    return triggered


def list_anomalies(
    db: Session,
    current: tuple[int, str] | None = None,
    include_archived: bool = False,
) -> list[models.Anomaly]:
    stmt = select(models.Anomaly).order_by(models.Anomaly.reported_at.desc())
    if current:
        uid, role = current
        if role != "admin":
            stmt = stmt.where(models.Anomaly.reported_by_user_id == uid)
    if not include_archived:
        stmt = stmt.where(models.Anomaly.archived_at.is_(None))

    return list(db.scalars(stmt).all())


def get_anomaly_contacts(db: Session, anomaly_id: int) -> dict | None:
    """返回异常订单关联的联系人，按真实分工区分：

    · driver  运输车配送员 —— 该单的 rider_user_id，或该单所在车次的驾驶员
    · station 楼下站点人员 —— 负责该楼栋的站点账号
    · student 收货学生
    """
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        return None
    order = db.get(models.Order, anomaly.order_id)
    if order is None:
        return {"anomaly_id": anomaly_id, "driver": None, "station": None,
                "student": None, "order_no": ""}

    def _brief(u: models.User | None) -> dict | None:
        if u is None:
            return None
        roles = [c.role for c in u.credentials]
        role = next((r for r in ("driver", "station") if r in roles), roles[0] if roles else "")
        return {"id": u.id, "name": u.name, "phone": u.phone,
                "email": u.email or "", "role": role}

    # 运输车配送员：优先该单直接责任人，其次车次驾驶员
    driver_user = db.get(models.User, order.rider_user_id) if order.rider_user_id else None
    if driver_user is None:
        trip = db.scalar(
            select(models.VehicleTrip).where(
                models.VehicleTrip.order_ids.isnot(None)
            ).order_by(models.VehicleTrip.scheduled_at.desc()).limit(1)
        )
        if trip is not None and trip.driver_name:
            driver_user = db.scalar(
                select(models.User).where(models.User.name == trip.driver_name)
            )

    # 楼下站点人员：负责该楼栋的 station
    station_user = None
    if order.dorm_building:
        for cand in db.scalars(select(models.User).limit(300)).all():
            roles = {c.role for c in cand.credentials}
            if "station" in roles and cand.dorm_building and same_building(
                    cand.dorm_building, order.dorm_building):
                station_user = cand
                break

    # 收货学生
    student = None
    if order.dorm_building and order.dorm_room and order.customer_name:
        candidates = list(
            db.scalars(
                select(models.User).where(
                    models.User.dorm_room == order.dorm_room,
                    models.User.name == order.customer_name,
                )
            )
        )
        student = next(
            (u for u in candidates if same_building(u.dorm_building, order.dorm_building)),
            None,
        )

    return {
        "anomaly_id": anomaly_id,
        "order_no": order.order_no,
        "driver": _brief(driver_user),
        "station": _brief(station_user),
        "student": _brief(student),
    }


def _located_label(a: models.Anomaly) -> str | None:
    """问题环节的可读名称，「其他」时带上管理员填写的说明。"""
    nt = a.located_node_type
    if not nt:
        return None
    if nt == "other":
        custom = (getattr(a, "located_custom", "") or "").strip()
        return "其他（%s）" % custom if custom else "其他"
    return NODE_LABELS.get(nt, nt)


def to_dict(a: models.Anomaly) -> dict:
    order = None
    return {
        "id": a.id,
        "order_id": a.order_id,
        "anomaly_type": a.anomaly_type,
        "anomaly_type_label": ANOMALY_TYPES.get(a.anomaly_type, a.anomaly_type),
        "reported_at": a.reported_at.isoformat(),
        "reported_by": a.reported_by,
        "reported_role": a.reported_role,
        "description": a.description,
        "status": a.status,
        "status_label": ANOMALY_STATUS.get(a.status, a.status),
        "located_node_type": a.located_node_type,
        "located_custom": getattr(a, "located_custom", "") or "",
        "located_node_label": _located_label(a),
        "handle_log": a.handle_log,
        "compensation_granted": a.compensation_granted,
        "compensation_amount": a.compensation_amount,
        "resolution": a.resolution,
    }