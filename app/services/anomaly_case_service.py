# -*- coding: utf-8 -*-
"""异常工单：定级、SLA、阶段推进与准入门槛。"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models

STAGES = ["intake", "verify", "action", "close", "retro"]
STAGE_LABELS = {
    "intake": "受理",
    "verify": "核查",
    "action": "处置",
    "close": "结案",
    "retro": "复盘",
}
ATTRIBUTIONS = {
    "merchant": "商家",
    "rider": "配送人员",
    "station": "楼下站点",
    "student": "学生",
    "force_majeure": "不可抗力",
    "platform": "平台系统问题",
}
# 这些定责视为「需要补偿」；不可抗力/学生责任不强制赔付
NEED_PAY = {"merchant", "rider", "station", "platform"}

# 定位到的环节 → 建议责任方 + 理由
NODE_TO_ATTRIBUTION = {
    "pickup": ("merchant", "问题出在商家取餐之前，通常是餐品本身缺件、错餐或包装破损"),
    "external_handover": ("rider", "问题出在校外交接环节，属配送方在运输起点的交接责任"),
    "internal_transport": ("rider", "问题出在校内运输途中，属配送方运输责任"),
    "site_arrival": ("station", "问题出在楼下站点，属站点交接或上楼配送责任"),
    "dorm_delivery": ("student", "已送达寝室；若学生否认收到，需核对送达照片与接收人"),
    "completed": ("student", "流程已完结；若学生仍称未收到，需核对送达凭证"),
}

# 每一类定责的判定依据（给界面展示，帮助管理员做判断）
ATTRIBUTION_GUIDE = {
    "merchant": {
        "when": "取餐时就发现问题：餐品缺件、错餐、包装破损、商家漏做",
        "evidence": "商家取餐节点的照片、餐品明细、商家确认记录",
    },
    "rider": {
        "when": "校外交接之后、到达楼下站点之前丢失或损坏",
        "evidence": "交接节点照片、GPS 轨迹、运输车次记录",
    },
    "station": {
        "when": "已到楼下站点，但没送上楼、放错位置或交接给错人",
        "evidence": "到站节点、上楼配送节点、站点交接照片",
    },
    "student": {
        "when": "已送达寝室并有凭证，学生称未收到或错拿他人餐品",
        "evidence": "送达节点照片、送达时间、接收人签字/照片",
    },
    "force_majeure": {
        "when": "天气、封楼、电梯故障、突发管制等不可控因素",
        "evidence": "节点备注、现场照片、当时的通行限制通知",
    },
    "platform": {
        "when": "系统未推送通知、定位错误、状态错乱、页面故障导致配送失败",
        "evidence": "反馈报修记录、后端日志、节点缺失情况",
    },
}

SLA_HOURS = {"P1": 2, "P2": 4, "P3": 24}
PRIORITY_LABELS = {"P1": "紧急", "P2": "一般", "P3": "低"}


def compute_priority(db: Session, order: models.Order | None) -> str:
    """自动定级：重复异常或高价值 -> P1；未送达可补送 -> P3；其余 P2。"""
    if order is not None:
        prior = (
            db.query(models.Anomaly)
            .filter(models.Anomaly.order_id == order.id)
            .count()
        )
        if prior >= 1:
            return "P1"
    return "P2"


def build_case_no(anomaly_id: int) -> str:
    return "AN-%s-%04d" % (datetime.now().strftime("%Y%m%d"), anomaly_id)


def init_case(db: Session, anomaly: models.Anomaly) -> models.Anomaly:
    """上报异常时初始化工单字段（幂等）。"""
    if anomaly.case_no:
        return anomaly
    order = db.get(models.Order, anomaly.order_id)
    anomaly.case_no = build_case_no(anomaly.id)
    anomaly.priority = compute_priority(db, order)
    anomaly.stage = "intake"
    hours = SLA_HOURS.get(anomaly.priority, 4)
    anomaly.sla_due_at = datetime.now() + timedelta(hours=hours)
    if not anomaly.evidence:
        anomaly.evidence = [
            {"kind": "report", "note": "异常上报：%s" % (anomaly.description or "无描述"),
             "at": datetime.now().isoformat(timespec="seconds"), "by": anomaly.reported_by or "系统"},
        ]
    db.commit()
    db.refresh(anomaly)
    return anomaly


def sla_state(anomaly: models.Anomaly) -> dict:
    """SLA 剩余时间与超时判定。"""
    if not anomaly.sla_due_at:
        return {"due": None, "left_minutes": None, "overdue": False}
    left = (anomaly.sla_due_at - datetime.now()).total_seconds() / 60.0
    return {
        "due": anomaly.sla_due_at.isoformat(timespec="seconds"),
        "left_minutes": int(left),
        "overdue": left < 0,
    }


def gate_check(anomaly: models.Anomaly, to_stage: str, payload=None) -> tuple[bool, str]:
    """检查能否推进到 to_stage；返回 (是否通过, 不通过原因)。"""
    if to_stage not in STAGES:
        return False, "未知阶段"
    cur = STAGES.index(anomaly.stage) if anomaly.stage in STAGES else 0
    tgt = STAGES.index(to_stage)
    if tgt != cur + 1:
        return False, "只能逐阶段推进（当前「%s」）" % STAGE_LABELS.get(anomaly.stage, anomaly.stage)

    if to_stage == "action":
        conclusion = ((payload.verify_conclusion if payload else "") or anomaly.verify_conclusion or "").strip()
        if not conclusion:
            return False, "请填写核查结论"

    if to_stage == "close":
        attribution = ((payload.attribution if payload else "") or anomaly.attribution or "").strip()
        if attribution not in ATTRIBUTIONS:
            return False, "请先定责（商家 / 配送人员 / 楼下站点 / 学生 / 不可抗力 / 平台系统问题）"
        if attribution in NEED_PAY and not anomaly.compensation_granted:
            return False, "该定责需要补偿，请先完成补偿再结案"

    if to_stage == "retro":
        summary = ((payload.close_summary if payload else "") or anomaly.close_summary or "").strip()
        if not summary:
            return False, "请填写结案报告"

    return True, ""


def advance(db: Session, anomaly: models.Anomaly, payload) -> models.Anomaly:
    """推进到下一阶段；不满足门槛时抛 ValueError。"""
    to_stage = (payload.to_stage or "").strip()
    ok, reason = gate_check(anomaly, to_stage, payload)
    if not ok:
        raise ValueError(reason)

    if payload.assignee_user_id:
        anomaly.assignee_user_id = payload.assignee_user_id
    if payload.verify_conclusion:
        anomaly.verify_conclusion = payload.verify_conclusion
    if payload.attribution:
        anomaly.attribution = payload.attribution
    if payload.close_summary:
        anomaly.close_summary = payload.close_summary

    anomaly.stage = to_stage
    # 同步旧的 status 字段，保持列表徽标一致
    if to_stage == "verify":
        anomaly.status = "investigating"
    elif to_stage == "action":
        anomaly.status = "located" if anomaly.located_node_type else "investigating"
    elif to_stage in ("close", "retro"):
        anomaly.status = "resolved"

    ev = list(anomaly.evidence or [])
    note = payload.evidence_note or ("推进到「%s」" % STAGE_LABELS.get(to_stage, to_stage))
    ev.append({
        "kind": "stage",
        "note": note,
        "at": datetime.now().isoformat(timespec="seconds"),
        "by": "管理员",
        "stage": to_stage,
    })
    anomaly.evidence = ev

    anomaly.handle_log.append({
        "action": STAGE_LABELS.get(to_stage, to_stage),
        "operator": "管理员",
        "detail": note,
        "ts": datetime.now().isoformat(),
    })
    db.commit()
    db.refresh(anomaly)
    return anomaly


def _suggest_attribution(anomaly: models.Anomaly) -> str:
    """按定位环节给出建议责任方；定位缺失时返回空。"""
    node = (anomaly.located_node_type or "").strip()
    if not node:
        return ""
    hit = NODE_TO_ATTRIBUTION.get(node)
    return hit[0] if hit else ""


def _suggest_reason(anomaly: models.Anomaly) -> str:
    """建议责任方的理由（给界面一句话说明）。"""
    node = (anomaly.located_node_type or "").strip()
    if not node:
        return ""
    hit = NODE_TO_ATTRIBUTION.get(node)
    return hit[1] if hit else ""


def to_case_dict(db: Session, anomaly: models.Anomaly) -> dict:
    """工单视图：给前端阶段条与门槛提示用。"""
    order = db.get(models.Order, anomaly.order_id)
    assignee = db.get(models.User, anomaly.assignee_user_id) if anomaly.assignee_user_id else None
    idx = STAGES.index(anomaly.stage) if anomaly.stage in STAGES else 0
    nxt = STAGES[idx + 1] if idx + 1 < len(STAGES) else None
    gate_ok, gate_reason = (True, "") if nxt is None else gate_check(anomaly, nxt, None)
    return {
        "case_no": anomaly.case_no or "",
        "priority": anomaly.priority or "P2",
        "priority_label": PRIORITY_LABELS.get(anomaly.priority or "P2", ""),
        "stage": anomaly.stage or "intake",
        "stage_label": STAGE_LABELS.get(anomaly.stage or "intake", ""),
        "stages": [{"key": s, "label": STAGE_LABELS[s], "done": i <= idx}
                   for i, s in enumerate(STAGES)],
        "next_stage": nxt,
        "next_stage_label": STAGE_LABELS.get(nxt, "") if nxt else "",
        "gate_ok": gate_ok,
        "gate_reason": gate_reason,
        "sla": sla_state(anomaly),
        "attribution": anomaly.attribution or "",
        "attribution_label": ATTRIBUTIONS.get(anomaly.attribution or "", ""),
        "attribution_options": [{"key": k, "label": v} for k, v in ATTRIBUTIONS.items()],
        "assignee": assignee.name if assignee else "",
        "verify_conclusion": anomaly.verify_conclusion or "",
        "close_summary": anomaly.close_summary or "",
        "evidence": anomaly.evidence or [],
        "order_no": order.order_no if order else "",
        "suggested_attribution": _suggest_attribution(anomaly),
        "suggested_reason": _suggest_reason(anomaly),
        "attribution_guide": [
            {"key": k, "label": v, "when": ATTRIBUTION_GUIDE[k]["when"],
             "evidence": ATTRIBUTION_GUIDE[k]["evidence"]}
            for k, v in ATTRIBUTIONS.items()
        ],
        "need_pay": (anomaly.attribution in NEED_PAY) if anomaly.attribution else False,
        "compensation_granted": anomaly.compensation_granted,
        "archived_at": anomaly.archived_at.isoformat(timespec="seconds") if anomaly.archived_at else "",
        "archive_note": anomaly.archive_note or "",
    }


def archive(db: Session, anomaly: models.Anomaly, note: str = "") -> models.Anomaly:
    """归档：仅已到底盘（retro）的工单可归档，归档后不在工作台显示。"""
    if anomaly.stage != "retro":
        raise ValueError("只有走到「复盘」的完结工单才能归档")
    if anomaly.archived_at is not None:
        raise ValueError("该工单已归档")
    anomaly.archived_at = datetime.now()
    anomaly.archive_note = (note or "").strip()
    ev = list(anomaly.evidence or [])
    ev.append({"kind": "archive", "note": "工单归档" + ("：" + note if note else ""),
               "at": datetime.now().isoformat(timespec="seconds"), "by": "管理员"})
    anomaly.evidence = ev
    db.commit()
    db.refresh(anomaly)
    return anomaly


def unarchive(db: Session, anomaly: models.Anomaly) -> models.Anomaly:
    """从归档库取回工作台。"""
    if anomaly.archived_at is None:
        raise ValueError("该工单未归档")
    anomaly.archived_at = None
    anomaly.archive_note = ""
    db.commit()
    db.refresh(anomaly)
    return anomaly


def archive_categories(db: Session) -> list[dict]:
    """归档库的分类统计：按定责 + 按异常类型。"""
    from ..constants import ANOMALY_TYPES

    rows = db.scalars(
        select(models.Anomaly).where(models.Anomaly.archived_at.isnot(None))
    ).all()

    by_attr: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for a in rows:
        k = a.attribution or ""
        by_attr[k] = by_attr.get(k, 0) + 1
        t = a.anomaly_type or ""
        by_type[t] = by_type.get(t, 0) + 1

    return [
        {
            "group": "attribution",
            "label": "按定责",
            "items": [
                {"key": k, "label": ATTRIBUTIONS.get(k, "未定责"), "count": v}
                for k, v in sorted(by_attr.items(), key=lambda x: -x[1])
            ],
        },
        {
            "group": "type",
            "label": "按异常类型",
            "items": [
                {"key": k, "label": ANOMALY_TYPES.get(k, k), "count": v}
                for k, v in sorted(by_type.items(), key=lambda x: -x[1])
            ],
        },
    ]
