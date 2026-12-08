"""3.9 取证与风险回归测试：关键节点缺证、OCR 寝室号判定、风险权重分级。

直接调用服务层，不依赖本地 socket（沙箱禁 socket 时 TestClient 不可用）。
"""
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ["DATABASE_URL"] = f"sqlite:///{BASE / 'test_tmp.db'}"
os.environ["REDIS_URL"] = ""

import pytest  # noqa: E402

from app import models, schemas  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services import order_service, risk_monitor_service, risk_service  # noqa: E402
from app.services.image_audit import (  # noqa: E402
    _extract_room_numbers,
    _levenshtein,
    judge_room_mismatch,
)

Base.metadata.create_all(bind=engine)


@pytest.fixture()
def db():
    session = SessionLocal()
    # 自包含：清空业务表，避免共享 test_tmp.db 的残留影响断言
    for model in (models.NotificationUserState, models.Notification, models.PhotoRecord,
                  models.DeliveryNode, models.Anomaly, models.Order):
        session.query(model).delete()
    session.commit()
    try:
        yield session
    finally:
        session.close()


def _mk_order(db, order_no="FWEVD001"):
    payload = schemas.OrderCreate(
        order_no=order_no, customer_name="取证学生", dorm_building="致远居1栋",
        dorm_room="512", vendor_name="商家", food_items="餐品",
    )
    return order_service.create_order(db, payload)


def test_missing_proof_scored_and_notified(db):
    order = _mk_order(db)
    order = order_service.update_status(db, order.id, "handover", courier_name="骑手")
    db.refresh(order)

    assert risk_service.missing_proof_nodes(order) == ["校外交接"]
    risk = risk_service.assess_risk(order)
    assert risk["score"] >= 50
    assert any("校外交接" in r for r in risk["reasons"])

    # 推进入口已自动触发检查：通知应已生成
    notifs = db.query(models.Notification).filter(
        models.Notification.order_id == order.id,
        models.Notification.title.like("关键节点缺证提醒%"),
    ).all()
    assert notifs, "推进到校交接时应自动生成缺证提醒"

    # 重复检查不重复发
    result = risk_monitor_service.check_order_risk(db, order)
    assert result["proof_alerted"] is False


def test_proof_clears_after_photo_upload(db):
    order = _mk_order(db, "FWEVD002")
    order = order_service.update_status(db, order.id, "handover")
    db.refresh(order)
    node = db.query(models.DeliveryNode).filter_by(
        order_id=order.id, node_type="external_handover"
    ).first()
    db.add(models.PhotoRecord(
        order_id=order.id, node_id=node.id, file_path="uploads/x.png",
        audit_status="passed", audit_metrics={}, audit_result={}, reject_reason="",
    ))
    db.commit()
    db.refresh(order)
    assert risk_service.missing_proof_nodes(order) == []


def test_ocr_room_number_extraction():
    assert _extract_room_numbers("致远居1栋502室") == ["502"]
    assert _extract_room_numbers("订单FW2026092901 寝室502") == ["502"]
    assert "502" in _extract_room_numbers("A502")
    assert _extract_room_numbers("电话13800000000") == []


def test_levenshtein():
    assert _levenshtein("502", "502") == 0
    assert _levenshtein("502", "503") == 1
    assert _levenshtein("502", "02") == 1


def test_room_mismatch_grading():
    assert judge_room_mismatch("502", ["502"]) == (False, "寝室号一致")
    assert judge_room_mismatch("502", []) == (False, "未读到寝室号，不判不一致")

    ok, reason = judge_room_mismatch("502", ["02"])
    assert ok is False and "疑似" in reason

    ok, reason = judge_room_mismatch("502", ["503"])
    assert ok is True and "不符" in reason

    ok, reason = judge_room_mismatch("502", ["5020"])
    assert ok is False and "疑似" in reason


def test_risk_weight_mismatch_levels():
    w, r = risk_service.photo_risk_weight(
        {"room_mismatch": True, "room_mismatch_reason": "识别到 503，与订单寝室号 502 不符"}
    )
    assert w == 70 and "不符" in r

    w, r = risk_service.photo_risk_weight({"room_mismatch": True}, node_type="dorm_delivery")
    assert w == 100

    w, r = risk_service.photo_risk_weight(
        {"room_mismatch": False, "has_order_no": True, "has_room": True}
    )
    assert w == 0

    assert risk_service.photo_risk_weight({"is_black": True})[0] == 60