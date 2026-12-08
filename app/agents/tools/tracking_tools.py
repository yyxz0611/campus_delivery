# -*- coding: utf-8 -*-
"""轨迹可操作工具：查询订单完整轨迹、推进配送节点、补录节点备注、查询节点照片。

权限复用 2.0 订单权限模型；推进/补录仅骑手本人订单或管理员。
自动审批开关（auto_approve）控制 Agent 是否能直接推进节点：
- 关闭：返回待确认提示，不实际执行
- 开启：直接推进
"""
from __future__ import annotations

import json

from langchain_core.tools import tool
from sqlalchemy import select

from ... import models
from ...constants import DELIVERY_ROLES, NODE_LABELS, ORDER_LABELS, ORDER_STATUS_FLOW, STATUS_TO_NODE
from ...services import order_service, tracking_service
from ..context import get_auto_approve, get_current_user, get_db
from .anomaly_tools import _can_access_order


def _get_order_with_access(order_no: str, write: bool = False):
    """返回 (order, error_msg)。write=True 时仅骑手本人订单或管理员可操作。"""
    db = get_db()
    current = get_current_user()
    order = order_service.get_order_by_no(db, order_no)
    if order is None:
        return None, f"未找到订单 {order_no}，请核对订单号。"
    if not _can_access_order(db, order, current):
        return None, "您无权访问该订单。"
    if write:
        uid, role = current
        if role == "student":
            return None, "学生只能查看轨迹，无法操作配送节点。"
        if role in DELIVERY_ROLES and order.rider_user_id != uid:
            return None, "只能操作自己负责的订单。"
    return order, None


@tool
def get_order_tracking(order_no: str) -> str:
    """查询订单完整配送轨迹：每个节点的时间、经纬度、配送员、照片地址与审核结论。

    参数 order_no：外卖订单号。
    """
    order, err = _get_order_with_access(order_no)
    if err:
        return err
    log = tracking_service.full_log(get_db(), order_no)
    return json.dumps(log, ensure_ascii=False, default=str)


@tool
def advance_order_status(order_no: str, note: str = "") -> str:
    """将订单推进到下一个配送环节（系统自动生成对应轨迹节点）。

    参数 order_no：外卖订单号；note：节点备注（可选）。
    仅骑手本人订单或管理员可执行。
    自动审批开启时直接推进；未开启时返回待确认提示、不实际执行。
    """
    order, err = _get_order_with_access(order_no, write=True)
    if err:
        return err
    old_status = order.status
    if old_status not in ORDER_STATUS_FLOW:
        return f"订单当前状态为 {ORDER_LABELS.get(old_status, old_status)}，无法继续推进。"
    idx = ORDER_STATUS_FLOW.index(old_status)
    if idx >= len(ORDER_STATUS_FLOW) - 1:
        return f"订单已是最终状态 {ORDER_LABELS.get(old_status, old_status)}，无需推进。"
    new_status = ORDER_STATUS_FLOW[idx + 1]

    if not get_auto_approve():
        return json.dumps(
            {
                "requires_confirmation": True,
                "order_no": order_no,
                "from_status": old_status,
                "to_status": new_status,
                "message": f"建议将订单 {order_no} 从「{ORDER_LABELS.get(old_status)}」推进到「{ORDER_LABELS.get(new_status)}」。当前未开启自动审批，请用户确认后再执行。",
            },
            ensure_ascii=False,
        )

    order_service.update_status(get_db(), order.id, new_status, note=note)
    return json.dumps(
        {
            "executed": True,
            "order_no": order_no,
            "from_status": old_status,
            "to_status": new_status,
            "node_type": STATUS_TO_NODE.get(new_status),
            "message": f"已推进订单 {order_no} 至「{ORDER_LABELS.get(new_status)}」，轨迹节点已生成。",
        },
        ensure_ascii=False,
    )


@tool
def add_tracking_note(order_no: str, node_type: str, note: str) -> str:
    """给订单的指定配送节点补录备注。

    参数 order_no：订单号；node_type：节点类型（pickup/external_handover/internal_transport/site_arrival/dorm_delivery/completed）；note：备注内容。
    仅骑手本人订单或管理员可执行。
    """
    order, err = _get_order_with_access(order_no, write=True)
    if err:
        return err
    if node_type not in NODE_LABELS:
        return f"未知节点类型 {node_type}。"
    db = get_db()
    node = db.scalar(
        select(models.DeliveryNode)
        .where(
            models.DeliveryNode.order_id == order.id,
            models.DeliveryNode.node_type == node_type,
        )
        .order_by(models.DeliveryNode.occurred_at.desc())
        .limit(1)
    )
    if node is None:
        return f"订单 {order_no} 还没有「{NODE_LABELS.get(node_type)}」节点。"
    node.note = note
    db.commit()
    return json.dumps(
        {"updated": True, "order_no": order_no, "node_type": node_type, "note": note},
        ensure_ascii=False,
    )


@tool
def get_node_photos(order_no: str) -> str:
    """查询订单各节点的照片：图片地址、审核状态、审核结论。

    参数 order_no：外卖订单号。
    """
    order, err = _get_order_with_access(order_no)
    if err:
        return err
    nodes = tracking_service.get_trajectory(get_db(), order.id)
    photos = []
    for n in nodes:
        for p in n["photos"]:
            photos.append(
                {
                    "node_label": n["node_label"],
                    "node_type": n["node_type"],
                    "photo_id": p["id"],
                    "image_url": "/static/" + p["file_path"],
                    "audit_status": p["audit_status"],
                    "reject_reason": p["reject_reason"],
                }
            )
    return json.dumps(
        {"order_no": order_no, "photo_count": len(photos), "photos": photos},
        ensure_ascii=False,
    )


TRACKING_TOOLS = [get_order_tracking, advance_order_status, add_tracking_note, get_node_photos]