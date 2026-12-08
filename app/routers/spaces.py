"""楼道空间数据接口：楼栋 + 楼层 + 寝室 三级空间定位。

约定：
- 所有 building 入参统一先过 `building_service.normalize_building` 再查库。
  楼栋名有「致远居6栋 / 致远居六栋 / 致远居 6 号楼」等多种写法，
  绕过归一直接用原始字符串查库就会查不到（3.4 已踩过这个坑）。
- 楼层数据带 `verified` 闸门：未人工校对的楼层只用于展示，不参与配送决策。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..auth_deps import require_role
from ..database import get_db
from ..services.building_service import normalize_building, same_building

router = APIRouter(prefix="/api/spaces", tags=["spaces"])


@router.get("/buildings")
def list_buildings(current: tuple[int, str] = Depends(require_role()), db: Session = Depends(get_db)):
    """楼栋列表 + 每栋已录入的楼层数与已校对楼层数。"""
    rows = db.execute(
        select(models.BuildingFloor.building, models.BuildingFloor.floor, models.BuildingFloor.verified)
        .order_by(models.BuildingFloor.building, models.BuildingFloor.floor)
    ).all()
    buildings: dict[str, dict] = {}
    for b, f, verified in rows:
        item = buildings.setdefault(
            b, {"building": b, "floors": [], "floor_count": 0, "verified_floors": 0}
        )
        item["floors"].append(f)
        item["floor_count"] += 1
        if verified:
            item["verified_floors"] += 1
    return list(buildings.values())


@router.get("/buildings/{building}/floors")
def list_floors(
    building: str,
    current: tuple[int, str] = Depends(require_role()),
    db: Session = Depends(get_db),
):
    """某栋楼的楼层骨架（矢量路径 / 楼梯 / 出口 / 大厅 / 消防控制室）。"""
    b = normalize_building(building)
    rows = db.scalars(
        select(models.BuildingFloor)
        .where(models.BuildingFloor.building == b)
        .order_by(models.BuildingFloor.floor)
    ).all()
    return [
        {
            "id": r.id,
            "building": r.building,
            "floor": r.floor,
            "skeleton": r.skeleton,
            "functional_rooms": r.functional_rooms,
            "source": r.source,
            "verified": r.verified,
            "remark": r.remark,
        }
        for r in rows
    ]


@router.get("/buildings/{building}/floors/{floor}/rooms")
def list_rooms(
    building: str,
    floor: int,
    current: tuple[int, str] = Depends(require_role()),
    db: Session = Depends(get_db),
):
    """某层的寝室位置清单（坐标归一化 0~1、侧别、同侧序号、最近楼梯）。"""
    b = normalize_building(building)
    rows = db.scalars(
        select(models.RoomSpot)
        .where(models.RoomSpot.building == b, models.RoomSpot.floor == floor)
        .order_by(models.RoomSpot.corridor, models.RoomSpot.seq)
    ).all()
    # 该层有（未送达）订单的寝室 → 室内平面图高亮显示
    room_nos = [r.room_no for r in rows]
    ordered: set[str] = set()
    if room_nos:
        for o in db.scalars(
            select(models.Order).where(
                models.Order.dorm_building == b,
                models.Order.dorm_room.in_(room_nos),
                models.Order.status.notin_(("delivered", "cancelled")),
            )
        ).all():
            ordered.add(o.dorm_room)
    return [
        {
            "id": r.id,
            "building": r.building,
            "floor": r.floor,
            "room_no": r.room_no,
            "corridor": r.corridor,
            "side": r.side,
            "seq": r.seq,
            "x": r.x,
            "y": r.y,
            "w": r.w,
            "h": r.h,
            "nearest_stair": r.nearest_stair,
            "tags": r.tags,
            "has_order": r.room_no in ordered,
        }
        for r in rows
    ]


@router.get("/lookup")
def lookup(
    building: str,
    room_no: str,
    current: tuple[int, str] = Depends(require_role()),
    db: Session = Depends(get_db),
):
    """订单里的寝室号 → 空间位置（楼层 / 楼道 / 侧别 / 序号 / 最近楼梯）。

    这是「订单 → 位置」的转换入口，寻路与照片核对都用它。
    """
    b = normalize_building(building)
    r = db.scalar(
        select(models.RoomSpot)
        .where(models.RoomSpot.building == b, models.RoomSpot.room_no == room_no)
        .order_by(models.RoomSpot.floor)
    )
    if r is None:
        return {"found": False, "building": b, "room_no": room_no, "floor": None}
    return {
        "found": True,
        "building": r.building,
        "floor": r.floor,
        "room_no": r.room_no,
        "corridor": r.corridor,
        "side": r.side,
        "seq": r.seq,
        "nearest_stair": r.nearest_stair,
        "x": r.x,
        "y": r.y,
        "w": r.w,
        "h": r.h,
    }


@router.get("/building/{building}/floor-from-room/{room_no}")
def floor_from_room(
    building: str,
    room_no: str,
    current: tuple[int, str] = Depends(require_role()),
    db: Session = Depends(get_db),
):
    """按楼栋 + 寝室号反查楼层（订单侧查楼层用）。"""
    b = normalize_building(building)
    r = db.scalar(
        select(models.RoomSpot)
        .where(models.RoomSpot.building == b, models.RoomSpot.room_no == room_no)
        .order_by(models.RoomSpot.floor)
    )
    return {"building": b, "room_no": room_no, "floor": r.floor if r else None}


@router.get("/tasks")
def tasks(
    building: str,
    floor: int,
    current: tuple[int, str] = Depends(require_role("admin", "driver", "station")),
    db: Session = Depends(get_db),
):
    """某楼栋某层的待送任务清单（按 seq 排序），用于楼道内动线。

    未人工校对（verified=False）的楼层只展示不参与配送决策 → 返回空清单并说明原因。
    """
    b = normalize_building(building)
    fl = db.scalar(
        select(models.BuildingFloor).where(
            models.BuildingFloor.building == b, models.BuildingFloor.floor == floor
        )
    )
    if fl is None:
        raise HTTPException(404, "该楼层暂无空间数据")
    if not fl.verified:
        return {
            "building": b,
            "floor": floor,
            "verified": False,
            "hint": "该楼层数据尚未人工校对，暂不用于配送决策",
            "tasks": [],
        }

    spots = db.scalars(
        select(models.RoomSpot)
        .where(models.RoomSpot.building == b, models.RoomSpot.floor == floor)
        .order_by(models.RoomSpot.corridor, models.RoomSpot.seq)
    ).all()
    room_nos = [s.room_no for s in spots]
    orders = []
    if room_nos:
        candidates = db.scalars(
            select(models.Order).where(
                models.Order.dorm_room.in_(room_nos),
                models.Order.status.notin_(("delivered", "cancelled")),
            )
        ).all()
        orders = [o for o in candidates if same_building(o.dorm_building, b)]

    by_room: dict[str, list[models.Order]] = {}
    for o in orders:
        by_room.setdefault(o.dorm_room, []).append(o)

    task_list = []
    for s in spots:
        group = by_room.get(s.room_no, [])
        if not group:
            continue
        head = group[0]
        task_list.append(
            {
                "room_no": s.room_no,
                "corridor": s.corridor,
                "side": s.side,
                "seq": s.seq,
                "order_count": len(group),
                "order_no": head.order_no,
                "customer_name": head.customer_name,
                "nearest_stair": s.nearest_stair,
                "x": s.x,
                "y": s.y,
            }
        )
    return {"building": b, "floor": floor, "verified": True, "tasks": task_list}