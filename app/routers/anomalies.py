"""异常应急处理路由。

上报与列表按身份过滤；定位、核查、补偿、闭环等处置动作仅管理员（3.4 鉴权收口）。
鉴权在函数体内显式判定，便于不依赖 socket 的服务层级回归测试。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import get_db
from ..security import parse_token
from ..services import anomaly_case_service, anomaly_service

router = APIRouter(prefix="/api/anomalies", tags=["anomalies"])


def _require_admin(x_auth_token: str | None) -> tuple[int, str]:
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] != "admin":
        raise HTTPException(403, "仅管理员可处置异常")
    return current


@router.post("", response_model=schemas.AnomalyOut)
def report(payload: schemas.AnomalyCreate, x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    try:
        current = parse_token(x_auth_token)
        uid = current[0] if current else None
        role = current[1] if current else ""
        return anomaly_service.report_anomaly(db, payload, reported_by_user_id=uid, reported_role=role)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.get("")
def list_anomalies(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    current = parse_token(x_auth_token)
    return [anomaly_service.to_dict(a) for a in anomaly_service.list_anomalies(db, current=current)]


@router.get("/archived")
def list_archived(
    group: str | None = None,
    key: str | None = None,
    keyword: str | None = None,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """归档库：已完结并归档的卷宗，支持分类筛选与关键词搜索。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可查看归档库")

    rows = list(db.scalars(
        select(models.Anomaly)
        .where(models.Anomaly.archived_at.isnot(None))
        .order_by(models.Anomaly.archived_at.desc())
        .limit(500)
    ).all())

    if group == "attribution" and key:
        rows = [a for a in rows if (a.attribution or "") == key]
    elif group == "type" and key:
        rows = [a for a in rows if (a.anomaly_type or "") == key]

    if keyword:
        kw = keyword.strip()
        out = []
        for a in rows:
            order = db.get(models.Order, a.order_id)
            hay = " ".join([
                a.case_no or "", a.description or "", a.verify_conclusion or "",
                a.close_summary or "", order.order_no if order else "",
                order.customer_name if order else "",
            ])
            if kw in hay:
                out.append(a)
        rows = out

    from ..services import anomaly_case_service
    result = []
    for a in rows:
        d = anomaly_service.to_dict(a)
        d["case"] = anomaly_case_service.to_case_dict(db, a)
        d["archived_at"] = a.archived_at.isoformat(timespec="seconds") if a.archived_at else ""
        d["archive_note"] = a.archive_note or ""
        result.append(d)
    return result


@router.get("/archive_categories")
def archive_categories(
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """归档库分类统计（按定责 / 按异常类型）。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可查看")
    return anomaly_case_service.archive_categories(db)


@router.get("/{anomaly_id}/contacts")
def contacts(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    c = anomaly_service.get_anomaly_contacts(db, anomaly_id)
    if c is None:
        raise HTTPException(404, "异常不存在")
    return c


@router.post("/{anomaly_id}/locate")
def locate(
    anomaly_id: int,
    payload: schemas.AnomalyLocate,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """管理员手动指定问题环节。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可定位问题环节")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    try:
        anomaly = anomaly_service.locate_anomaly(
            db, anomaly_id, node_type=payload.node_type, custom=payload.custom
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return anomaly_service.to_dict(anomaly)

@router.post("/{anomaly_id}/handle")
def handle(
    anomaly_id: int,
    payload: schemas.AnomalyHandle,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    try:
        a = anomaly_service.add_handle_log(db, anomaly_id, payload.action, payload.operator, payload.detail)
        return anomaly_service.to_dict(a)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/{anomaly_id}/compensate")
def compensate(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    try:
        a = anomaly_service.compensate(db, anomaly_id)
        return anomaly_service.to_dict(a)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/{anomaly_id}/resolve")
def resolve(
    anomaly_id: int,
    resolution: str = "",
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    _require_admin(x_auth_token)
    try:
        a = anomaly_service.resolve(db, anomaly_id, resolution)
        return anomaly_service.to_dict(a)
    except ValueError as e:
        raise HTTPException(404, str(e))


@router.post("/check-timeouts")
def check_timeouts(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    triggered = anomaly_service.check_timeouts(db)
    return {"triggered": [anomaly_service.to_dict(a) for a in triggered]}


@router.post("/{anomaly_id}/advance")
def advance_case(
    anomaly_id: int,
    payload: schemas.AnomalyAdvance,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """把工单推进到下一阶段（有准入门槛，不满足会返回原因）。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可推进工单")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    anomaly = anomaly_case_service.init_case(db, anomaly)
    try:
        anomaly_case_service.advance(db, anomaly, payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return anomaly_case_service.to_case_dict(db, anomaly)


@router.get("/{anomaly_id}/case")
def case_detail(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """工单视图（阶段条、门槛、SLA、证据链）。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    anomaly = anomaly_case_service.init_case(db, anomaly)
    return anomaly_case_service.to_case_dict(db, anomaly)


@router.post("/{anomaly_id}/settle")
def settle_anomaly(
    anomaly_id: int,
    payload: schemas.AnomalySettle,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """协商结算：给补偿对象入账、对责任对象扣款，并通知各方。已结算过会拒绝。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可执行结算")
    try:
        anomaly = anomaly_service.settle(
            db, anomaly_id,
            amount=payload.amount,
            target_user_id=payload.target_user_id,
            penalty_user_id=payload.penalty_user_id,
            note=payload.note or "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return anomaly_service.to_dict(anomaly)


@router.get("/{anomaly_id}/settle_parties")
def settle_parties(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """结算弹窗用：可选的补偿对象与责任对象（该订单相关人员）。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可查看")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    order = db.get(models.Order, anomaly.order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")

    contacts = anomaly_service.get_anomaly_contacts(db, anomaly_id) or {}
    parties = []
    for key, label in (("student", "收货学生"), ("driver", "运输车配送员"), ("station", "楼下站点")):
        p = contacts.get(key)
        if p:
            parties.append({"id": p["id"], "name": p["name"], "role": key, "role_label": label})
    return {
        "anomaly_id": anomaly_id,
        "order_no": order.order_no,
        "settled": bool(anomaly.compensation_granted),
        "settled_amount": anomaly.compensation_amount or 0,
        "parties": parties,
        "default_amount": float(settings.compensation_amount or 5),
    }


@router.post("/{anomaly_id}/archive")
def archive_anomaly(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    note: str = "",
    db: Session = Depends(get_db),
):
    """归档：仅「复盘」完结工单可归档，归档后不在工作台显示。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可归档")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    try:
        anomaly = anomaly_case_service.archive(db, anomaly, note)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "anomaly_id": anomaly_id,
            "archived_at": anomaly.archived_at.isoformat(timespec="seconds")}


@router.post("/{anomaly_id}/unarchive")
def unarchive_anomaly(
    anomaly_id: int,
    x_auth_token: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """从归档库取回工作台。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可操作")
    anomaly = db.get(models.Anomaly, anomaly_id)
    if anomaly is None:
        raise HTTPException(404, "异常不存在")
    try:
        anomaly_case_service.unarchive(db, anomaly)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "anomaly_id": anomaly_id}
