"""楼道空间数据回归测试：楼栋归一接入、lookup 反查、楼层骨架、任务清单的 verified 闸门。

直接调用路由函数，不依赖本地 socket（沙箱禁 socket 时 TestClient 不可用）。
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
from app.routers import spaces  # noqa: E402
from app.services import order_service  # noqa: E402

Base.metadata.create_all(bind=engine)

ADMIN = (1, "admin")
RIDER = (2, "driver")

FLOOR_SKELETON = {
    "corridors": [
        {"id": "C1", "name": "西楼道", "path": "M 0.160,0.080 L 0.160,0.780",
         "stairs": [{"id": "S1", "x": 0.135, "y": 0.40, "w": 0.05, "h": 0.09, "daily": True}],
         "exits": [{"dir": "up", "x": 0.16, "y": 0.04}, {"dir": "down", "x": 0.16, "y": 0.81}]},
    ],
    "hall": {"x": 0.05, "y": 0.85, "w": 0.90, "h": 0.12},
    "control_room": {"x": 0.665, "y": 0.48, "w": 0.05, "h": 0.12},
}


@pytest.fixture()
def db():
    session = SessionLocal()
    for model in (models.RoomSpot, models.BuildingFloor, models.Order):
        session.query(model).delete()
    session.commit()
    # 一层楼骨架 + 两个寝室（左侧/右侧各一）
    session.add(models.BuildingFloor(
        building="致远居6栋", floor=5, skeleton=FLOOR_SKELETON, functional_rooms=[],
        source="survey", verified=False, remark="测试数据",
    ))
    session.add(models.RoomSpot(
        building="致远居6栋", floor=5, room_no="6502", corridor="C1", side="R", seq=14,
        x=0.19, y=0.75, w=0.10, h=0.05, nearest_stair="S1", tags=[],
    ))
    session.add(models.RoomSpot(
        building="致远居6栋", floor=5, room_no="6503", corridor="C1", side="L", seq=12,
        x=0.03, y=0.73, w=0.10, h=0.06, nearest_stair="S1", tags=[],
    ))
    session.commit()
    try:
        yield session
    finally:
        session.close()


def test_building_aliases_resolve_to_same_data(db):
    """楼栋名四种写法必须查到同一份数据（T2：禁止绕归一查库）。"""
    for alias in ["致远居6栋", "致远居六栋", "致远居6号楼", "致远居 6 栋"]:
        floors = spaces.list_floors(building=alias, current=ADMIN, db=db)
        assert len(floors) == 1, (alias, floors)
        assert floors[0]["floor"] == 5
        rooms = spaces.list_rooms(building=alias, floor=5, current=ADMIN, db=db)
        assert {r["room_no"] for r in rooms} == {"6502", "6503"}, (alias, rooms)


def test_lookup_returns_floor_and_position(db):
    r = spaces.lookup(building="致远居六栋", room_no="6502", current=ADMIN, db=db)
    assert r["found"] is True
    assert r["floor"] == 5
    assert r["corridor"] == "C1"
    assert r["side"] == "R"
    assert r["nearest_stair"] == "S1"

    missing = spaces.lookup(building="致远居6栋", room_no="9999", current=ADMIN, db=db)
    assert missing["found"] is False
    assert missing["floor"] is None


def test_floor_from_room(db):
    r = spaces.floor_from_room(building="致远居6号楼", room_no="6503", current=ADMIN, db=db)
    assert r["floor"] == 5


def test_buildings_list(db):
    items = spaces.list_buildings(current=ADMIN, db=db)
    assert len(items) == 1
    assert items[0]["building"] == "致远居6栋"
    assert items[0]["floor_count"] == 1
    assert items[0]["verified_floors"] == 0


def test_tasks_blocked_until_verified(db):
    """未人工校对的楼层不参与配送决策 → 空清单 + 明确提示。"""
    payload = schemas.OrderCreate(
        order_no="FWSPC001", customer_name="空间学生", dorm_building="致远居6栋",
        dorm_room="6502", vendor_name="商家", food_items="餐品",
    )
    order_service.create_order(db, payload)

    blocked = spaces.tasks(building="致远居6栋", floor=5, current=RIDER, db=db)
    assert blocked["verified"] is False
    assert blocked["tasks"] == []
    assert "校对" in blocked["hint"]

    fl = db.query(models.BuildingFloor).filter_by(building="致远居6栋", floor=5).one()
    fl.verified = True
    db.commit()

    ok = spaces.tasks(building="致远居六栋", floor=5, current=RIDER, db=db)
    assert ok["verified"] is True
    assert len(ok["tasks"]) == 1
    task = ok["tasks"][0]
    assert task["room_no"] == "6502"
    assert task["order_count"] == 1
    assert task["order_no"] == "FWSPC001"