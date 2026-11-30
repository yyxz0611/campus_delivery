"""楼栋归一在调度坐标侧生效的回归测试（3.5）。

覆盖：
- 归一后命中真实楼栋坐标（「致远居一栋」=「致远居1栋」）
- 未知楼栋回退到致远居锚点，不再被哈希偏移甩到校园外
- 校园内已知楼栋与校门均落在锚点邻域内
- 订单来源统一为手动录入
- 调度按归一楼栋分组，同一栋楼不拆成多个车次
"""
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
from app.services.amap_client import haversine  # noqa: E402

Base.metadata.create_all(bind=engine)


def test_normalized_building_hits_real_coords():
    assert dispatch_service._coords("致远居一栋") == dispatch_service._coords("致远居1栋")
    assert dispatch_service._coords("致远居 1 号楼") == dispatch_service._coords("致远居1栋")
    assert dispatch_service._coords("致远居二栋") == dispatch_service._coords("致远居2栋")
    assert dispatch_service._coords("致远居 3 号楼") == dispatch_service._coords("致远居3栋")


def test_unknown_building_falls_back_inside_campus():
    for unknown in ("竹园9栋", "梅园1栋", "不存在楼栋"):
        got = dispatch_service._coords(unknown)
        assert got == dispatch_service.CAMPUS_ANCHOR, (unknown, got)
        assert haversine(got, dispatch_service.CAMPUS_ANCHOR) < 1.0


def test_known_buildings_and_gates_near_anchor():
    for name, coord in dispatch_service.CAMPUS_BUILDINGS.items():
        assert haversine(coord, dispatch_service.CAMPUS_ANCHOR) < 1000, (name, coord)
    for name, coord in dispatch_service.GATES.items():
        assert haversine(coord, dispatch_service.CAMPUS_ANCHOR) < 2000, (name, coord)


def test_order_source_is_always_manual():
    db = SessionLocal()
    try:
        payload = schemas.OrderCreate(
            order_no="FWSRCTEST01", customer_name="来源测试", dorm_building="致远居一栋",
            dorm_room="512", vendor_name="商家", food_items="餐品", source="ocr",
        )
        order = order_service.create_order(db, payload)
        assert order.source == "manual", order.source
        assert order.dorm_building == "致远居1栋", order.dorm_building
    finally:
        db.close()


def test_dispatch_groups_normalized_buildings():
    db = SessionLocal()
    try:
        db.query(models.Order).delete()
        db.commit()
        a = schemas.OrderCreate(
            order_no="FWSRCTEST02", customer_name="甲", dorm_building="致远居1栋",
            dorm_room="512", vendor_name="商家", food_items="餐品",
        )
        order_service.create_order(db, a).status = "handover"
        legacy = models.Order(
            order_no="FWSRCTEST03", customer_name="乙", dorm_building="致远居一栋",
            dorm_room="513", vendor_name="商家", food_items="餐品",
            status="handover", source="manual",
        )
        db.add(legacy)
        db.commit()

        plan = dispatch_service.plan_dispatch(db)
        buildings = [b for t in plan.get("trips", []) for b in t.get("buildings", [])]
        assert buildings.count("致远居1栋") == 1, buildings
        assert "致远居一栋" not in buildings, buildings

        for trip in plan.get("trips", []):
            for point in trip.get("route", []):
                d = haversine([point["lon"], point["lat"]], dispatch_service.CAMPUS_ANCHOR)
                assert d < 2000, (point, d)
    finally:
        db.close()