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
from .risk_service import assess_risk

ALERT_TITLE_PREFIX = "高风险订单预警"


def _already_alerted(db: Session, order_id: int) -> bool:
    stmt = (
        select(models.Notification)
        .where(
            models.Notification.order_id == order_id,
            models.Notification.target_role == "admin",
            models.Notification.title.like(f"{ALERT_TITLE_PREFIX}%"),
        )
        .limit(1)
    )
    return db.scalar(stmt) is not None


def check_order_risk(db: Session, order: models.Order) -> dict:
    """检查单个订单风险；达到高风险且未提醒过时，向管理员发送预警通知。"""
    anomaly = db.scalar(
        select(models.Anomaly).where(models.Anomaly.order_id == order.id).limit(1)
    )
    risk = assess_risk(order, has_anomaly=anomaly is not None)

    if risk["level"] != "high":
        return {"checked": True, "alerted": False, "risk": risk}
    if _already_alerted(db, order.id):
        return {"checked": True, "alerted": False, "risk": risk}

    reasons = "；".join(risk["reasons"])
    notify(
        db,
        order.id,
        f"{ALERT_TITLE_PREFIX}：{order.order_no}",
        f"订单 {order.order_no} 当前风险分数 {risk['score']}（高风险）。原因：{reasons}。请及时跟进处理。",
        target_role="admin",
    )
    return {"checked": True, "alerted": True, "risk": risk}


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