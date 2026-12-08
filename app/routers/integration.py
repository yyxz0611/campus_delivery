# -*- coding: utf-8 -*-
"""第三方外卖平台对接（契约 + mock）。

真实对接前提：
  1. 平台开放平台入驻（企业资质、回调白名单）
  2. 商户授权（拿到门店维度的事件订阅）
  3. 签名密钥由平台下发

在没有资质阶段，本模块提供：
  · GET  /api/integration/contract      契约定义（字段、事件、错误码）
  · POST /api/integration/{platform}/push  mock 事件接收（含签名校验与幂等）
  · GET  /api/integration/logs          接入日志
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..security import parse_token
from ..services import order_service
from ..services.building_service import normalize_building

router = APIRouter(prefix="/api/integration", tags=["integration"])

# mock 密钥（真实环境从平台获取，放 .env，不入库不入代码）
MOCK_SECRET = "mock-secret-for-local-test"

FIELD_MAP = [
    {"platform": "order_id", "local": "order_no", "required": True, "note": "平台订单号，作为幂等键"},
    {"platform": "receiver_name", "local": "customer_name", "required": True, "note": ""},
    {"platform": "receiver_phone", "local": "customer_phone", "required": False,
     "note": "脱敏手机号可用于匹配学生账号"},
    {"platform": "poi_address", "local": "dorm_building + dorm_room", "required": True,
     "note": "需按「楼栋+寝室」解析，建议平台侧结构化返回"},
    {"platform": "shop_name", "local": "vendor_name", "required": True, "note": ""},
    {"platform": "detail", "local": "food_items", "required": False, "note": "商品明细"},
    {"platform": "delivered_at", "local": "delivered_at", "required": True,
     "note": "骑手点送达时间，决定是否需要超时补偿"},
]

EVENTS = [
    {"name": "order.delivered", "when": "骑手点「已送达」",
     "effect": "创建订单并置为 delivered，同时写入 complete 节点"},
    {"name": "order.cancelled", "when": "订单取消/退款",
     "effect": "若已入库则置为 cancelled，不再派送"},
]


def _sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@router.get("/contract")
def contract(x_auth_token: str | None = Header(None)):
    """对接契约（给平台方/联调同学看的一页说明）。"""
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录")
    return {
        "version": "1.0-mock",
        "purpose": "骑手点送达后自动把订单录入校内配送系统，替代手工录入",
        "prerequisites": [
            "平台开放平台入驻（企业资质）",
            "商户侧事件订阅授权",
            "回调地址加入平台白名单",
            "签名密钥下发（存服务端 .env）",
        ],
        "callback": {
            "method": "POST",
            "path": "/api/integration/{platform}/push",
            "headers": {"X-Signature": "HMAC-SHA256(body, secret) 的十六进制"},
            "idempotent_by": "order_id（同号重复推送只处理一次）",
        },
        "fields": FIELD_MAP,
        "events": EVENTS,
        "error_codes": [
            {"code": 400, "meaning": "字段缺失或格式错误"},
            {"code": 401, "meaning": "签名校验失败"},
            {"code": 409, "meaning": "订单号已存在且状态不允许覆盖"},
        ],
        "notes": [
            "本系统不做支付，只做校内二次配送的履约追踪。",
            "手机号默认脱敏存储，仅用于匹配学生账号与联系。",
            "楼栋名入库前会归一（致远居六栋 = 致远居6栋）。",
        ],
    }


@router.post("/{platform}/push")
async def push_event(
    platform: str,
    request: Request,
    x_signature: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """mock 事件接收：校验签名 → 幂等入库 → 返回处理结果。"""
    raw = await request.body()
    body = {}
    try:
        import json as _json
        body = _json.loads(raw.decode("utf-8") or "{}")
    except Exception:
        raise HTTPException(400, "请求体不是合法 JSON")

    if x_signature:
        expect = _sign(MOCK_SECRET, raw)
        if not hmac.compare_digest(expect, x_signature):
            raise HTTPException(401, "签名校验失败")

    event = (body.get("event") or "order.delivered").strip()
    data = body.get("data") or {}
    order_no = str(data.get("order_id") or "").strip()
    if not order_no:
        raise HTTPException(400, "缺少 order_id")

    exists = db.scalar(select(models.Order).where(models.Order.order_no == order_no))
    if exists is not None:
        if event == "order.cancelled" and exists.status != "cancelled":
            exists.status = "cancelled"
            db.commit()
            return {"ok": True, "action": "cancelled", "order_no": order_no}
        return {"ok": True, "action": "skipped", "reason": "订单已存在", "order_no": order_no}

    if event == "order.cancelled":
        return {"ok": True, "action": "ignored", "reason": "订单未入库，无需要取消"}

    building = normalize_building(data.get("building") or data.get("poi_address") or "")
    room = str(data.get("room") or "").strip()
    if not building or not room:
        raise HTTPException(400, "缺少楼栋或寝室号（建议平台结构化返回）")

    order = models.Order(
        order_no=order_no,
        customer_name=(data.get("receiver_name") or "").strip() or "未提供",
        customer_phone=(data.get("receiver_phone") or "").strip(),
        dorm_building=building,
        dorm_room=room,
        vendor_name=(data.get("shop_name") or "").strip() or "平台订单",
        food_items=(data.get("detail") or ""),
        status="delivered",
        source="ocr",  # 沿用既有枚举：外部自动录入
        delivered_at=datetime.now(),
        expected_delivery_at=datetime.now(),
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    db.add(models.DeliveryNode(
        order_id=order.id, node_type="completed",
        note="平台推送：骑手已点送达", courier_name=platform or "平台",
        location_source="manual",
    ))
    db.commit()

    return {
        "ok": True,
        "action": "created",
        "order_id": order.id,
        "order_no": order.order_no,
        "building": building,
        "room": room,
    }


@router.get("/logs")
def integration_logs(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    """看最近由平台推送产生的订单（source 为外部录入）。"""
    current = parse_token(x_auth_token)
    if not current or current[1] != "admin":
        raise HTTPException(403, "仅管理员可查看")
    rows = list(db.scalars(
        select(models.Order).order_by(models.Order.created_at.desc()).limit(50)
    ).all())
    return [
        {
            "order_no": o.order_no,
            "customer_name": o.customer_name,
            "dorm_building": o.dorm_building,
            "dorm_room": o.dorm_room,
            "status": o.status,
            "source": o.source,
            "created_at": o.created_at.isoformat(timespec="seconds") if o.created_at else "",
        }
        for o in rows
    ]
