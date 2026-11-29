# -*- coding: utf-8 -*-
"""AI 助手的风险监管工具：查询高风险订单、触发去重后的管理员预警。仅管理员可用。"""
from __future__ import annotations

import json

from langchain_core.tools import tool
from sqlalchemy import select

from ... import models
from ...services import risk_monitor_service
from ...services.risk_service import assess_risk
from ..context import get_current_user, get_db


def _require_admin() -> tuple[str | None, object | None]:
    current = get_current_user()
    if current is None:
        return "未获取到登录身份，无法执行风险监管操作。", None
    _, role = current
    if role != "admin":
        return "风险监管仅对管理员开放，你当前的身份无权执行该操作。", None
    return None, get_db()


@tool
def list_high_risk_orders() -> str:
    """查询当前所有高风险订单（风险分数 >= 60），仅管理员可用。

    返回每笔高风险订单的订单号、风险分数与风险原因，供管理员跟进处理。
    """
    err, db = _require_admin()
    if err:
        return err

    orders = list(
        db.scalars(
            select(models.Order).where(models.Order.status.notin_(("delivered", "cancelled")))
        )
    )
    high_risk = []
    for order in orders:
        anomaly = db.scalar(
            select(models.Anomaly).where(models.Anomaly.order_id == order.id).limit(1)
        )
        risk = assess_risk(order, has_anomaly=anomaly is not None)
        if risk["level"] == "high":
            high_risk.append(
                {"order_no": order.order_no, "score": risk["score"], "reasons": risk["reasons"]}
            )
    return json.dumps({"high_risk_count": len(high_risk), "orders": high_risk}, ensure_ascii=False)


@tool
def scan_risk_and_alert() -> str:
    """扫描全部进行中订单的风险，对高风险且尚未提醒过的订单向管理员发送预警通知，仅管理员可用。

    同一订单的高风险预警只发一次（自动去重），通知会出现在管理员的消息中心。
    """
    err, db = _require_admin()
    if err:
        return err

    summary = risk_monitor_service.scan_all_orders(db)
    return json.dumps(summary, ensure_ascii=False)


RISK_TOOLS = [list_high_risk_orders, scan_risk_and_alert]