# -*- coding: utf-8 -*-
"""重建致远居 6 栋某一层的寝室点位（room_spots），与三维视图内置几何一致。

背景
    1) 原 seed 只录了 C1、C2 两列（53 点），C3 整列缺失 → 三维视图接入接口数据后
       东楼道左右房间全空；
    2) C1 右列少了 6502 一间（13 间应为 14 间），导致该列所有房间整体南移一格。

本脚本按已验证的布局规则整层重建，可重复执行（先删后插）：
- 每列 15 格模数：楼梯占 1 格、阳台占 2 格（统一第 7、8 格），其余为寝室
- 楼梯所在列：level 1 是楼梯，房间从 level 2 起
- 阳台所在列：level 7、8 空出，房间序号顺延
- x 为归一化列坐标；y 从 0.73（level 1，紧邻南端横廊）每格向北递减 0.05

用法
    python scripts/seed_room_spots.py               # 重建 致远居6栋 5 层（81 间）
    python scripts/seed_room_spots.py --dry         # 只打印不写库
    python scripts/seed_room_spots.py --db other.db
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

BUILDING = "致远居6栋"
FLOOR = 5

Y_TOP = 0.73      # level 1 的 y（最南）
Y_STEP = 0.05     # 每向北一格递减
W = 0.10
H = 0.0538
BALCONY_LEVELS = [7, 8]

# (corridor, side, x, start_level, 房号序列)
COLS = [
    ("C1", "L", 0.03, 1, list(range(6501, 6527, 2)), BALCONY_LEVELS, "S1"),
    ("C1", "R", 0.19, 2, list(range(6502, 6529, 2)), [], "S1"),
    ("C2", "L", 0.37, 2, list(range(6527, 6555, 2)), [], "S2"),
    ("C2", "R", 0.53, 1, list(range(6530, 6556, 2)), BALCONY_LEVELS, "S2"),
    ("C3", "L", 0.71, 2, list(range(6582, 6554, -2)), [], "S3"),
    ("C3", "R", 0.87, 1, list(range(6579, 6553, -2)), BALCONY_LEVELS, "S3"),
]


def build_rows() -> list[dict]:
    rows: list[dict] = []
    for cid, side, x, start, nos, holes, stair in COLS:
        skip = set(holes)
        cur = start
        for i, no in enumerate(nos):
            while cur in skip:
                cur += 1
            level = cur
            cur += 1
            rows.append({
                "building": BUILDING,
                "floor": FLOOR,
                "room_no": str(no),
                "corridor": cid,
                "side": side,
                "seq": level if start > 1 else i + 1,
                "x": x,
                "y": round(Y_TOP - (level - 1) * Y_STEP, 4),
                "w": W,
                "h": H,
                "nearest_stair": stair,
                "tags": json.dumps([], ensure_ascii=False),
            })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                 "campus_delivery.db"))
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    rows = build_rows()
    print("%s %dF 待写入 %d 间" % (BUILDING, FLOOR, len(rows)))
    for cid, side, *_ in COLS:
        sel = [r for r in rows if r["corridor"] == cid and r["side"] == side]
        print("   %s%s: %2d 间  %s … %s" % (cid, side, len(sel), sel[0]["room_no"], sel[-1]["room_no"]))
    if args.dry:
        return 0

    con = sqlite3.connect(args.db)
    cur = con.cursor()
    cur.execute("delete from room_spots where building=? and floor=?", (BUILDING, FLOOR))
    cur.executemany(
        "insert into room_spots (building, floor, room_no, corridor, side, seq, x, y, w, h, nearest_stair, tags)"
        " values (:building, :floor, :room_no, :corridor, :side, :seq, :x, :y, :w, :h, :nearest_stair, :tags)",
        rows,
    )
    con.commit()
    total = cur.execute("select count(*) from room_spots where building=? and floor=?",
                        (BUILDING, FLOOR)).fetchone()[0]
    con.close()
    print("写入完成：现共 %d 间" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
