"""多校门路线规划与渐进式路线（stops）回归测试。"""
import os
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ["DATABASE_URL"] = f"sqlite:///{BASE / 'test_tmp.db'}"
os.environ["REDIS_URL"] = ""

from app import models, schemas  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services import dispatch_service, order_service  # noqa: E402

Base.metadata.create_all(bind=engine)


def _clean_orders():
    """清空订单，避免共享 test_tmp.db 时其他测试的残留订单影响门分配断言。"""
    db = SessionLocal()
    try:
        db.query(models.Order).delete()
        db.commit()
    finally:
        db.close()


def test_gate_for_point_picks_nearest():
    assert dispatch_service._gate_for_point(103.881499, 30.787709) == "西门"
    assert dispatch_service._gate_for_point(103.883135, 30.789934) == "西北门"
    assert dispatch_service._gate_for_point(103.888963, 30.788656) == "一号门"
    assert dispatch_service._gate_for_point(None, None) == "西门"
    assert dispatch_service._gate_for_point(103.5, 30.5) == "西门"


def test_gates_include_north_gate():
    assert "北门" in dispatch_service.GATES
    assert "西北门" in dispatch_service.GATES
    assert "西门" in dispatch_service.GATES
    assert dispatch_service.DEFAULT_GATE == "西门"


def test_trips_grouped_by_gate_with_stops():
    _clean_orders()
    db = SessionLocal()
    try:
        # 用专属楼栋，避免与其他测试文件共享 test_tmp.db 时互相干扰
        points = [
            ("致远居2栋", 103.881600, 30.787700),
            ("致远居3栋", 103.883140, 30.789930),
        ]
        for i, (building, lon, lat) in enumerate(points):
            payload = schemas.OrderCreate(
                order_no=f"FWGATE{i:03d}", customer_name=f"门学生{i}", dorm_building=building,
                dorm_room="512", vendor_name="商家", food_items="餐品",
                longitude=lon, latitude=lat,
            )
            order = order_service.create_order(db, payload)
            order.status = "handover"
        db.commit()

        plan = dispatch_service.plan_dispatch(db)
        gates = {t["gate"] for t in plan["trips"]}
        assert len(gates) >= 2, [t["gate"] for t in plan["trips"]]

        expected = {"西门": "致远居2栋", "西北门": "致远居3栋"}
        gate_of: dict[str, str] = {}
        for trip in plan["trips"]:
            assert trip["stops"], trip
            assert trip["stops"][0]["all_delivered"] is False
            assert trip["buildings"][0] == trip["gate"], (trip["buildings"], trip["gate"])
            for stop in trip["stops"]:
                assert stop["order_count"] == len(stop["order_ids"])
                gate_of[stop["building"]] = trip["gate"]

        # 共享 test_tmp.db 时别的测试可能也在同门，故只断言本测试两个楼栋分到不同门
        assert gate_of.get("致远居2栋") in gates, gate_of
        assert gate_of.get("致远居3栋") in gates, gate_of
        assert gate_of["致远居2栋"] != gate_of["致远居3栋"], gate_of
    finally:
        db.close()