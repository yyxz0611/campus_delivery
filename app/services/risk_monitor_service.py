"""风险监管服务：照片上传后检查订单风险，高风险时定向提醒管理员（带持久化查重）。

设计要点：
- 报警是否发出由确定性规则决定（assess_risk >= 60），不依赖大模型，避免漏报；
- 同一订单的高风险提醒只发一次：用 notifications 表按「订单 + target_role=admin + 标题前缀」查重，
  跨重启有效，不新增表；
- 提醒只发管理员（target_role="admin"），学生与骑手不可见。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from .notification_service import notify
from .risk_service import assess_risk, missing_proof_nodes

ALERT_TITLE_PREFIX = "高风险订单预警"
MISSING_PROOF_PREFIX = "关键节点缺证提醒"


def _already_alerted(db: Session, order_id: int, prefix: str = ALERT_TITLE_PREFIX) -> bool:
    stmt = (
        select(models.Notification)
        .where(
            models.Notification.order_id == order_id,
            models.Notification.target_role == "admin",
            models.Notification.title.like(f"{prefix}%"),
        )
        .limit(1)
    )
    return db.scalar(stmt) is not None


def check_order_risk(db: Session, order: models.Order) -> dict:
    """检查单个订单风险。

    分两类提醒（均持久化查重、只发管理员）：
    1. 关键节点缺证：校外交接 / 到寝交接已发生但没照片 —— 无论订单是否终态都要提醒；
    2. 高风险预警：assess_risk 达到 high 时定向提醒。
    """
    missing = missing_proof_nodes(order)
    proof_alerted = False
    if missing and not _already_alerted(db, order.id, MISSING_PROOF_PREFIX):
        notify(
            db,
            order.id,
            f"{MISSING_PROOF_PREFIX}：{order.order_no}",
            f"订单 {order.order_no} 的关键节点缺少照片凭证：{'、'.join(missing)}。"
            f"请提醒责任人补拍上传（缺证不阻断配送流程，但需留痕）。",
            target_role="admin",
            event_type="risk_alert",
        )
        proof_alerted = True

    anomaly = db.scalar(
        select(models.Anomaly).where(models.Anomaly.order_id == order.id).limit(1)
    )
    risk = assess_risk(order, has_anomaly=anomaly is not None)

    if risk["level"] != "high":
        return {"checked": True, "alerted": False, "proof_alerted": proof_alerted,
                "missing_proof": missing, "risk": risk}
    if _already_alerted(db, order.id):
        return {"checked": True, "alerted": False, "proof_alerted": proof_alerted,
                "missing_proof": missing, "risk": risk}

    reasons = "；".join(risk["reasons"])
    notify(
        db,
        order.id,
        f"{ALERT_TITLE_PREFIX}：{order.order_no}",
        f"订单 {order.order_no} 当前风险分数 {risk['score']}（高风险）。原因：{reasons}。请及时跟进处理。",
        target_role="admin",
        event_type="risk_alert",
    )
    return {"checked": True, "alerted": True, "proof_alerted": proof_alerted,
            "missing_proof": missing, "risk": risk}


def scan_all_orders(db: Session) -> dict:
    """扫描全部非终态订单的风险并触发去重后的管理员提醒，返回扫描摘要。"""
    orders = list(
        db.scalars(
            select(models.Order).where(models.Order.status.notin_(("delivered", "cancelled")))
        )
    )
    high_risk: list[dict] = []
    alerted = 0
    for order in orders:
        result = check_order_risk(db, order)
        if result["risk"]["level"] == "high":
            high_risk.append(
                {
                    "order_no": order.order_no,
                    "score": result["risk"]["score"],
                    "reasons": result["risk"]["reasons"],
                }
            )
        if result["alerted"]:
            alerted += 1
    return {"scanned": len(orders), "high_risk_count": len(high_risk), "alerted": alerted, "high_risk": high_risk}