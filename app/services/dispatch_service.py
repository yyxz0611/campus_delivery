"""统筹调度：运输车车次规划、校内最优路线（贪心 TSP）、宿舍楼下人力分配。

路线距离优先使用高德「步行路径规划」的真实路网距离；未配置 AMAP_KEY 时降级为球面直线距离。
"""
from __future__ import annotations

import logging
import math
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from .amap_client import amap, haversine
from .building_service import normalize_building

logger = logging.getLogger(__name__)

# 校园楼栋「楼下站点」真实经纬度（lon, lat）—— 均在路网道路上，便于高德步行规划顺着路网走。
# 来源：高德地理编码接口（v3/geocode/geo）按「成都工业学院郫都校区致远居N栋」地址库匹配，2026-11-30 实测。
# 高德 POI 侧只有「致远居」整体与「致远居1舍」两点、**没有分栋 POI**（place/text 搜「致远居N舍」
# 会被模糊匹配回退到 1 舍），因此分栋坐标取自地址库匹配点；未知楼栋回退到下方整体锚点。
CAMPUS_BUILDINGS = {
    "致远居1栋": [103.882494, 30.786671],
    "致远居2栋": [103.883837, 30.785939],
    "致远居3栋": [103.884196, 30.785792],
    "致远居4栋": [103.885540, 30.785103],
    "致远居5栋": [103.884681, 30.786494],
    "致远居6栋": [103.886034, 30.785882],
}
# 致远居宿舍区锚点（高德 POI 实测：成都工业学院郫都校区致远居 103.884634, 30.785989）。
# 未知楼栋一律回退到该锚点，保证路线点始终落在校园内，不再出现「楼栋跳到校外」。
CAMPUS_ANCHOR = [103.884634, 30.785989]
# 校门（校外骑手交接点）。多门交接：按订单坐标就近分配大门，订单无坐标时默认西门。
# 北门坐标取自高德地址库匹配值（与一号门同一点，高德未收录独立门 POI），现场门位需人工核实。
GATES = {
    "一号门": [103.888963, 30.788656],
    "北门": [103.888785, 30.788458],
    "西门": [103.881499, 30.787709],
    "西北门": [103.883135, 30.789934],
}
DEFAULT_GATE = "西门"

TRANSPORT_STATUSES = ["handover", "in_campus", "arrived_site", "dorm_delivery"]
VEHICLE_CAPACITY = 40
COURIER_CAPACITY = 30


def _coords(building: str) -> list[float]:
    """楼栋「楼下站点」坐标。

    先归一楼栋名再查表，因此「致远居一栋」「致远居 1 号楼」与「致远居1栋」命中同一坐标；
    未知楼栋回退到致远居锚点（校园内）并记录告警，不再做可能甩出校园的哈希偏移。
    """
    key = normalize_building(building)
    if key in CAMPUS_BUILDINGS:
        return CAMPUS_BUILDINGS[key]
    logger.warning("未知楼栋 %r（归一为 %r），已回退到致远居锚点坐标", building, key)
    return list(CAMPUS_ANCHOR)


_seg_cache: dict[tuple, dict] = {}


def _segment(a: tuple[float, float], b: tuple[float, float]) -> dict:
    """两楼栋间真实路径：{distance(米), polyline([[lon,lat],...])}，带缓存。"""
    key = (a, b) if a <= b else (b, a)
    if key in _seg_cache:
        return _seg_cache[key]
    seg: dict = {"distance": 0.0, "polyline": []}
    if amap.enabled:
        try:
            r = amap.walking(a, b)
            if r and r.get("distance") and r.get("polyline"):
                seg["distance"] = float(r["distance"])
                seg["polyline"] = r["polyline"]
        except Exception:
            pass
    if seg["distance"] <= 0 or not seg["polyline"]:
        seg["distance"] = haversine(a, b)
        seg["polyline"] = [[a[0], a[1]], [b[0], b[1]]]
    _seg_cache[key] = seg
    return seg


def _dist(a: list[float], b: list[float]) -> float:
    """两楼栋间真实距离（米）。"""
    return _segment((a[0], a[1]), (b[0], b[1]))["distance"]


def _gate_for_point(lon: float | None, lat: float | None) -> str:
    """按坐标就近选校门；无坐标时用默认西门（保持旧的交接约定）。"""
    if lon is None or lat is None:
        return DEFAULT_GATE
    return min(
        GATES.items(),
        key=lambda kv: (kv[1][0] - lon) ** 2 + (kv[1][1] - lat) ** 2,
    )[0]


def _gate_for_order(order: models.Order) -> str:
    """订单的校外交接门：按订单登记的经纬度就近分配。"""
    return _gate_for_point(order.longitude, order.latitude)


def _pick_gate(gate_name: str) -> tuple[str, list[float]]:
    """校外交接点：使用指定校门（未登记则回退默认西门）。"""
    gate = GATES.get(gate_name) or GATES[DEFAULT_GATE]
    return (gate_name if gate_name in GATES else DEFAULT_GATE), gate


def _build_route(buildings: list[str], gate_name: str = DEFAULT_GATE) -> list[dict]:
    """从指定校门出发的最近邻贪心路线，全程由高德道路折线拼接，避免出现直线穿楼。

    高德步行规划的 polyline 首末点是把起终点「吸附」到最近道路后的点。
    因此楼栋/大门标注点一律取折线首末点（吸附点），而不是手填坐标，
    这样画线路径 = 折线首点 → 折线 … → 折线末点，逐段首尾相接，完全贴合路网。
    """
    gate_name, gate = _pick_gate(gate_name)
    remaining = list(buildings)
    route: list[dict] = []
    current = gate
    first = True
    while remaining:
        nxt = min(remaining, key=lambda b: _dist(current, _coords(b)))
        remaining.remove(nxt)
        c = _coords(nxt)
        seg = _segment((current[0], current[1]), (c[0], c[1]))
        poly = seg["polyline"]
        if first:
            start = poly[0] if poly else [gate[0], gate[1]]
            route.append({"point": gate_name, "lon": start[0], "lat": start[1]})
            first = False
        for lon, lat in poly:
            route.append({"point": "", "lon": lon, "lat": lat})
        # 楼栋标注点用折线末点（道路吸附点），保证与前一段、后一段连续
        route.append({"point": nxt, "lon": poly[-1][0], "lat": poly[-1][1]})
        # 关键：下一段起点用「吸附点」而非手填坐标，否则每栋楼处折线会断开重连、多出直线
        current = (poly[-1][0], poly[-1][1])
    return route


def _order_summary(o: models.Order) -> dict:
    return {
        "id": o.id,
        "order_no": o.order_no,
        "customer_name": o.customer_name,
        "dorm_building": o.dorm_building,
        "dorm_room": o.dorm_room,
        "vendor_name": o.vendor_name,
        "food_items": o.food_items,
        "status": o.status,
    }


def plan_dispatch(db: Session) -> dict:
    orders = list(
        db.scalars(select(models.Order).where(models.Order.status.in_(TRANSPORT_STATUSES))).all()
    )
    order_map = {o.id: o for o in orders}

    by_gate: dict[str, dict[str, list[models.Order]]] = {}
    for o in orders:
        # 校门按订单经纬度就近分配（无坐标默认西门），门内再按归一楼栋聚合
        gate = _gate_for_order(o)
        by_gate.setdefault(gate, {}).setdefault(normalize_building(o.dorm_building), []).append(o)

    trips: list[dict] = []
    trip_no_idx = 0

    def _make_trip(gate_name: str, buildings: list[str], order_ids: list[int], idx: int) -> dict:
        route = _build_route(buildings, gate_name)
        gate_buildings = by_gate[gate_name]
        # stops：按送达顺序的站点，前端据此只画到「当前待送楼栋」
        stops = [
            {
                "building": b,
                "order_ids": [o.id for o in gate_buildings[b]],
                "order_count": len(gate_buildings[b]),
                "all_delivered": all(o.status == "delivered" for o in gate_buildings[b]),
            }
            for b in buildings
        ]
        return {
            "trip_no": f"TRIP{datetime.now().strftime('%H%M%S')}-{idx}",
            "gate": gate_name,
            "buildings": [p["point"] for p in route if p["point"]],
            "order_ids": order_ids,
            "orders": [_order_summary(order_map[oid]) for oid in order_ids],
            "load": len(order_ids),
            "route": route,
            "stops": stops,
        }

    for gate_name in sorted(by_gate):
        gate_buildings = by_gate[gate_name]
        current_load = VEHICLE_CAPACITY + 1  # 强制首车
        current_buildings: list[str] = []
        current_orders: list[int] = []

        for building, b_orders in gate_buildings.items():
            for o in b_orders:
                if current_load >= VEHICLE_CAPACITY:
                    if current_orders:
                        trips.append(_make_trip(gate_name, current_buildings, current_orders, trip_no_idx))
                        trip_no_idx += 1
                    current_load = 0
                    current_buildings = []
                    current_orders = []
                current_orders.append(o.id)
                current_load += 1
                if building not in current_buildings:
                    current_buildings.append(building)

        if current_orders:
            trips.append(_make_trip(gate_name, current_buildings, current_orders, trip_no_idx))
            trip_no_idx += 1

    # 人力分配：每楼栋按订单数与人均承载计算所需配送员
    staff: list[dict] = []
    for gate_buildings in by_gate.values():
        for building, b_orders in gate_buildings.items():
            needed = max(1, math.ceil(len(b_orders) / COURIER_CAPACITY))
            for i in range(needed):
                staff.append(
                    {
                        "dorm_building": building,
                        "courier_name": f"配送员{chr(65 + i)}{building[-1]}",
                        "order_count": min(COURIER_CAPACITY, len(b_orders) - i * COURIER_CAPACITY),
                        "time_window": "11:00-13:00",
                    }
                )

    return {"trips": trips, "staff": staff, "total_orders": len(orders), "vehicle_count": len(trips)}


def persist_plan(db: Session, plan: dict) -> dict:
    """将规划结果持久化为车次与人力分配记录。"""
    tripid = 0
    for t in plan["trips"]:
        db.add(
            models.VehicleTrip(
                trip_no=t["trip_no"],
                scheduled_at=datetime.now(),
                capacity=VEHICLE_CAPACITY,
                load=t["load"],
                route=t["route"],
                order_ids=t["order_ids"],
                status="scheduled",
            )
        )
        tripid += 1

    for s in plan["staff"]:
        db.add(
            models.StaffShift(
                dorm_building=s["dorm_building"],
                shift_time=datetime.now().strftime("%Y-%m-%d"),
                courier_name=s["courier_name"],
                order_count=s["order_count"],
                time_window=s["time_window"],
            )
        )
    db.commit()
    return plan


def latest_trips(db: Session) -> list[models.VehicleTrip]:
    return list(db.scalars(select(models.VehicleTrip).order_by(models.VehicleTrip.id.desc()).limit(20)).all())


def latest_staff(db: Session) -> list[models.StaffShift]:
    return list(db.scalars(select(models.StaffShift).order_by(models.StaffShift.id.desc()).limit(50)).all())