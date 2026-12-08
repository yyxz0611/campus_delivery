"""录入楼道空间数据（楼栋 → 楼层骨架 → 寝室位置）。

用法（在 campus_delivery 目录下执行）：
    python scripts/seed_spaces.py

数据来源与口径：
- 6 栋（致远居6栋）为「山」字形 3 条楼道，5 层房间号来自用户手绘 4 层平面图 + 5 层采样，
  **楼层偏移 = 每层 100 号**（4F=64xx / 5F=65xx / 3F=63xx）：
  西楼道左 6501..6525（13 间）/ 右 6504..6528（13 间，level1 为西楼梯，**无 6502**），
  中楼道左 6527..6553（14 间，level1 为中楼梯）/ 右 6530..6554（13 间），
  东楼道号段**缺实测，暂不录**：手绘图 4F 为 左 6466..6482 / 右 6435..6479，
  但 +100 后与中楼道左列 6535..6553 重叠；疏散图标注又是 左 6555..6579 / 右 6556..6582
  （奇偶相反）——两者矛盾，不做推测。
  三座楼梯左右交替：C1 在右列下端、C2 在左列下端、C3 在左列下端。
- 1–5 栋为 U 字型 2 条楼道（据公开资料），房间号段未知，先只录骨架、房号留空。
- 全部楼层 verified=False：人工数据必须校对后才允许用于配送决策。
- 坐标为归一化 0~1（X 东西向，Y 南北向，**0 = 北、1 = 南**），换分辨率不同的底图不用重标。
- seq 口径：**同侧自南向北第几间**（level 1 = 最南、紧邻下端横廊；西楼道左列 6501 为 level 1）。
  楼梯占位的列从 level 2 起（C1 右列、C2 左列的 level 1 是楼梯）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))

from app import models  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.services.building_service import normalize_building  # noqa: E402

# 平面坐标系统（归一化 0~1）
CORRIDOR_CX = {"C1": 0.16, "C2": 0.50, "C3": 0.84}
ROOM_W = 0.10
ROOM_TOP = 0.08
ROOM_SPAN = 0.70
STAIR_Y = 0.40
STAIR_H = 0.09
EXIT_TOP_Y = 0.04
EXIT_BOTTOM_Y = 0.81
HALL = {"x": 0.05, "y": 0.85, "w": 0.90, "h": 0.12}
CONTROL_ROOM = {"x": 0.665, "y": 0.48, "w": 0.05, "h": 0.12}

# 6 栋 5 层：楼道 → (左侧号段起止, 右侧号段起止, 步长)
FLOOR5_SEGMENTS = {
    # 楼道 → (左侧起, 左侧止, 右侧起, 右侧止, 左侧起始 level, 右侧起始 level)
    # level 1 紧邻下端横廊（最南），楼梯占位则该列从 level 2 起
    "C1": {"L": (6501, 6525), "R": (6504, 6528), "L_start": 1, "R_start": 2},
    "C2": {"L": (6527, 6553), "R": (6530, 6554), "L_start": 2, "R_start": 1},
    # 东楼道号段缺实测：手绘图 4F 为 左 6466..6482 / 右 6435..6479，
    # 但 +100 后与中楼道左列 6535..6553 重叠（撞唯一约束）；
    # 而疏散图标注是 左 6555..6579 / 右 6556..6582（奇偶相反）——两者矛盾。
    # 不做推测，东楼道暂不录房号，等实测。
    "C3": None,
}
# 楼梯占位（写入 functional_rooms，前端据此识别该格不是寝室）
STAIR_SLOTS = {
    "C1": {"side": "R", "level": 1, "id": "S1", "name": "西楼梯"},
    "C2": {"side": "L", "level": 1, "id": "S2", "name": "中楼梯"},
    "C3": {"side": "L", "level": 1, "id": "S3", "name": "东楼梯"},
}
CORRIDOR_NAMES = {"C1": "西楼道", "C2": "中楼道", "C3": "东楼道"}


def _seq(start: int, end: int, step: int) -> list[str]:
    out = []
    v = start
    while (v >= end) if step < 0 else (v <= end):
        out.append(str(v))
        v += step
    return out


def _room_geometry(corridor_id: str, side: str, index: int, count: int, start_level: int = 1) -> tuple[float, float, float, float]:
    """返回房间的 (x, y, w, h)。

    y 归一化：0 = 北（楼栋上端），1 = 南（下端横廊一侧）。
    按用户手绘实测：**号小的在 Y 方向上最靠近南端横廊**（6501 正对西楼梯），
    所以 level 1（最南）→ y 最大；level 递增 → y 递减。
    start_level：该列被楼梯占用 level 1 时传 2。
    """
    cx = CORRIDOR_CX[corridor_id]
    x = cx - 0.13 if side == "L" else cx + 0.03
    h = ROOM_SPAN / count
    # level 从 start_level 开始，level 1 在最南 → y = ROOM_TOP + ROOM_SPAN - level*h
    level = start_level + index
    y = ROOM_TOP + ROOM_SPAN - level * h
    return round(x, 4), round(y, 4), ROOM_W, round(h, 4)


def build_floor_rooms(building: str, floor: int) -> list[dict]:
    """按手绘实测号段生成房间点（仅 6 栋 5 层有实测号段）。"""
    rooms: list[dict] = []
    if building != "致远居6栋" or floor != 5:
        return rooms
    for corridor_id, seg in FLOOR5_SEGMENTS.items():
        if seg is None:
            continue  # 该楼道号段缺实测，不录
        for side in ("L", "R"):
            start, end = seg[side]
            numbers = _seq(start, end, 2 if end >= start else -2)
            start_level = seg[side + "_start"]
            for idx, no in enumerate(numbers):
                x, y, w, h = _room_geometry(corridor_id, side, idx, len(numbers), start_level)
                rooms.append(
                    {
                        "building": building,
                        "floor": floor,
                        "room_no": no,
                        "corridor": corridor_id,
                        "side": side,
                        "seq": start_level + idx,   # 同侧自南向北第几间（与手绘图 level 一致）
                        "x": x,
                        "y": y,
                        "w": w,
                        "h": h,
                        "nearest_stair": f"S{corridor_id[1]}",
                        "tags": [],
                    }
                )
    return rooms


def build_skeleton(building: str, floor: int, corridor_ids: list[str]) -> dict:
    """楼层矢量骨架：楼道走廊路径 / 楼梯 / 应急出口 / 大厅 / 消防控制室。"""
    corridors = []
    for cid in corridor_ids:
        cx = CORRIDOR_CX[cid]
        corridors.append(
            {
                "id": cid,
                "name": CORRIDOR_NAMES.get(cid, cid),
                "path": f"M {cx:.3f},{ROOM_TOP:.3f} L {cx:.3f},{ROOM_TOP + ROOM_SPAN:.3f}",
                "corridor": {"x": round(cx - 0.03, 4), "y": ROOM_TOP, "w": 0.06, "h": ROOM_SPAN},
                "stairs": [
                    {"id": f"S{cid[1]}", "x": round(cx - 0.025, 4), "y": STAIR_Y, "w": 0.05, "h": STAIR_H, "daily": True}
                ],
                "exits": [
                    {"dir": "up", "x": cx, "y": EXIT_TOP_Y},
                    {"dir": "down", "x": cx, "y": EXIT_BOTTOM_Y},
                ],
            }
        )
    return {"corridors": corridors, "hall": HALL, "control_room": CONTROL_ROOM}


def main() -> None:
    db = SessionLocal()
    try:
        # 幂等：重建空间数据
        db.query(models.RoomSpot).delete()
        db.query(models.BuildingFloor).delete()
        db.commit()

        # 6 栋（E 字型 3 楼道）：录 5 层（有房号）
        b6 = normalize_building("致远居6栋")
        for floor in (5,):
            db.add(
                models.BuildingFloor(
                    building=b6,
                    floor=floor,
                    skeleton=build_skeleton(b6, floor, ["C1", "C2", "C3"]),
                    functional_rooms=[
                        {
                            "kind": "楼梯",
                            "id": STAIR_SLOTS[cid]["id"],
                            "name": STAIR_SLOTS[cid]["name"],
                            "corridor": cid,
                            "side": STAIR_SLOTS[cid]["side"],
                            "level": STAIR_SLOTS[cid]["level"],
                        }
                        for cid in ("C1", "C2", "C3")
                    ],
                    source="survey",
                    verified=False,
                    remark="疏散图矢量化初版，房间号按现场标注规律生成，待人工校对",
                )
            )
        db.commit()
        for room in build_floor_rooms(b6, 5):
            db.add(models.RoomSpot(**room))
        db.commit()

        # 1–5 栋（U 字型 2 楼道）：先只录骨架，房号待现场实测
        for i in range(1, 6):
            b = normalize_building(f"致远居{i}栋")
            db.add(
                models.BuildingFloor(
                    building=b,
                    floor=5,
                    skeleton=build_skeleton(b, 5, ["C1", "C2"]),
                    functional_rooms=[],
                    source="survey",
                    verified=False,
                    remark="U 字型骨架（据公开资料），房间号段待现场实测",
                )
            )
        db.commit()

        floors = db.query(models.BuildingFloor).count()
        rooms = db.query(models.RoomSpot).count()
        print(f"空间数据已重建：楼层骨架 {floors} 条，寝室位置 {rooms} 条")
        print("  6 栋 5 层已录房号（verified=False，待人工校对）；1–5 栋仅有骨架")

        # 校验：按手绘实测核对
        bad = []
        c1 = db.query(models.RoomSpot).filter(
            models.RoomSpot.building == b6, models.RoomSpot.floor == 5,
            models.RoomSpot.corridor == "C1").all()
        nos = {r.room_no for r in c1}
        if "6502" in nos:
            bad.append("西楼道不应有 6502（该格是西楼梯）")
        if "6501" not in nos:
            bad.append("西楼道缺 6501（左列最底，正对楼梯）")
        for cor, seg in FLOOR5_SEGMENTS.items():
            if seg is None:
                continue
            for side in ("L", "R"):
                st, en = seg[side]
                want = {str(n) for n in _seq(st, en, 2 if en >= st else -2)}
                got = {
                    r.room_no for r in db.query(models.RoomSpot).filter(
                        models.RoomSpot.building == b6, models.RoomSpot.floor == 5,
                        models.RoomSpot.corridor == cor, models.RoomSpot.side == side).all()
                }
                if want != got:
                    bad.append(f"{cor} {side} 号段不符：缺 {sorted(want - got)} 多 {sorted(got - want)}")
        if bad:
            print("  [校验失败]")
            for b in bad:
                print("   -", b)
        else:
            print("  [校验通过] 5 层号段与手绘实测一致")
    finally:
        db.close()


if __name__ == "__main__":
    main()