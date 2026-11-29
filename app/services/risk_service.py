"""异常风险预测：基于可解释规则（停留时长、超时、历史异常、照片审核）为订单打分并输出风险等级。

演示级"轻 AI"：无需训练模型，用规则对未来配送风险做预判，输出可解释的原因列表。

图片风险口径（3.0）：
- 黑图 +60 / 花图 +30 / 模糊 +20 / 清晰但缺单号或未见外卖 +10 / 清晰且单号齐全 +0
- 同一节点重复上传以最新一张为准；跨节点取各自最新照片中的最高权重（不累计叠加）
- OCR / 视觉识别服务不可用（unverified）不加分：服务故障不应惩罚用户
"""
from __future__ import annotations

from datetime import datetime

from .. import models

PHOTO_RISK_BLACK = 60
PHOTO_RISK_FLOWER = 30
PHOTO_RISK_BLURRY = 20
PHOTO_RISK_REVIEW = 10


def photo_risk_weight(audit_result: dict) -> tuple[int, str]:
    """根据单张照片的审核结果计算风险权重，返回 (权重, 原因)。"""
    if audit_result.get("is_black"):
        return PHOTO_RISK_BLACK, "交接照片为黑图，无有效内容"
    if audit_result.get("is_flower_noise"):
        return PHOTO_RISK_FLOWER, "交接照片为花图，画面噪声异常"
    if audit_result.get("is_blurry"):
        return PHOTO_RISK_BLURRY, "交接照片过度模糊"
    if audit_result.get("has_food") is False:
        return PHOTO_RISK_REVIEW, "照片清晰但未识别到外卖内容"
    if audit_result.get("has_order_no") is False or audit_result.get("has_room") is False:
        return PHOTO_RISK_REVIEW, "照片清晰但未识别到订单号/寝室号"
    return 0, ""


def _photo_risk(order: models.Order) -> tuple[int, str]:
    """聚合订单全部照片的图片风险：同节点取最新一张，跨节点取最高权重。"""
    latest_by_node: dict[int | None, models.PhotoRecord] = {}
    for p in getattr(order, "photos", []) or []:
        cur = latest_by_node.get(p.node_id)
        if cur is None or (p.uploaded_at or datetime.min) > (cur.uploaded_at or datetime.min):
            latest_by_node[p.node_id] = p

    best_weight = 0
    best_reason = ""
    for p in latest_by_node.values():
        w, reason = photo_risk_weight(p.audit_result or {})
        if w > best_weight:
            best_weight = w
            best_reason = reason
    return best_weight, best_reason


def assess_risk(order: models.Order, has_anomaly: bool = False) -> dict:
    """计算订单风险。返回 {score, level, label, reasons}，score 0-100，level 为 low/medium/high。"""
    now = datetime.now()
    reasons: list[str] = []
    score = 0

    # 终态无风险
    if order.status in ("delivered", "cancelled"):
        return {"score": 0, "level": "low", "label": "低", "reasons": ["已进入终态，无配送风险"]}

    # 1. 停留时长：卡在最后环节多久未推进
    last_time = order.nodes[-1].occurred_at if order.nodes else order.created_at
    if last_time is not None:
        idle_min = (now - last_time).total_seconds() / 60
        if idle_min >= 30:
            score += 30
            reasons.append(f"最后环节已停留 {int(idle_min)} 分钟未推进")
        elif idle_min >= 15:
            score += 20
            reasons.append(f"最后环节已停留 {int(idle_min)} 分钟")
        elif idle_min >= 5:
            score += 10
            reasons.append(f"最后环节已停留 {int(idle_min)} 分钟")

    # 2. 超时 / 临近超时
    if order.expected_delivery_at is not None:
        remain_min = (order.expected_delivery_at - now).total_seconds() / 60
        if remain_min < 0:
            score += 40
            reasons.append("已超过预计送达时间")
        elif remain_min < 10:
            score += 20
            reasons.append("临近预计送达时间（不足 10 分钟）")

    # 3. 异常信号（权重最高）
    if order.status == "abnormal":
        score = 100
        reasons.append("该订单已发生异常")
    elif has_anomaly:
        score += 30
        reasons.append("该订单存在异常记录")

    # 4. 图片风险：照片审核结果加权（同节点最新一张、跨节点最高值）
    photo_score, photo_reason = _photo_risk(order)
    if photo_score > 0:
        score += photo_score
        reasons.append(photo_reason)

    score = max(0, min(score, 100))
    if score >= 60:
        level, label = "high", "高"
    elif score >= 20:
        level, label = "medium", "中"
    else:
        level, label = "low", "低"

    if not reasons:
        reasons.append("当前配送推进正常")

    return {"score": score, "level": level, "label": label, "reasons": reasons}