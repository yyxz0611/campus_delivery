"""重建演示数据：覆盖 3.4 的三处新能力（楼栋归一 / 节点照片 / 消息分身份）。

用法（在 campus_delivery 目录下）：
    python scripts/seed_demo_v2.py

特点：
- 楼栋名故意混用「致远居1栋」「致远居一栋」「致远居 1 号楼」三种写法，
  其中一部分绕过归一直接入库（模拟历史存量数据），另一半走正常录入路径（自动归一）；
- 含学生与两个配送岗位（配送车驾驶员 / 楼下站点人员）账号，便于登录多种身份核对消息中心的隔离与分角色文案；
- 含节点照片（正常图 / 黑图）与对应审核结论、风险预警通知。

可重复运行：每次先清空业务表再重建（users 与凭据保留并按需补齐）。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
os.chdir(BASE)
sys.path.insert(0, str(BASE))

from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app import models, schemas  # noqa: E402
from app.constants import PHOTO_AUDIT_STATUS_LABELS, PHOTO_AUDIT_TITLE_LABELS  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services import (  # noqa: E402
    anomaly_service,
    auth_service,
    image_audit,
    notification_service,
    order_service,
    risk_monitor_service,
)
from app.services.dispatch_service import GATES, _coords as building_coords  # noqa: E402

ORDER_STATUS_FLOW = ["pending", "picked", "handover", "in_campus", "arrived_site", "dorm_delivery", "delivered"]
STATUS_TO_NODE = {
    "picked": "pickup",
    "handover": "external_handover",
    "in_campus": "internal_transport",
    "arrived_site": "site_arrival",
    "dorm_delivery": "dorm_delivery",
    "delivered": "completed",
}
COURIERS = ["刘师傅", "陈师傅", "赵师傅"]
VEHICLES = ["川A·EV001", "川A·EV002"]

STUDENTS = [
    # (姓名, 手机号, 楼栋写法, 寝室号) —— 故意用三种不同写法验证归一
    ("张伟", "13711100001", "致远居一栋", "512"),
    ("李娜", "13711100002", "致远居2栋", "503"),
    ("王强", "13711100003", "致远居 3 号楼", "201"),
]
DELIVERY_STAFF = [
    ("刘师傅（配送车驾驶员）", "13722200001", "driver"),
    ("陈师傅（楼下站点）", "13722200002", "station"),
]
PASSWORD = "Pass1234"


def _gate_for(building: str) -> list[float]:
    """返回该楼栋就近的大门（校外交接点）；楼栋名走归一，命中真实坐标。"""
    b = building_coords(building)
    return min(GATES.items(), key=lambda kv: (kv[1][0] - b[0]) ** 2 + (kv[1][1] - b[1]) ** 2)[1]


def _node_coords(building: str, node_type: str) -> list[float]:
    """节点坐标：校外交接用大门坐标，校内节点用楼栋坐标（均经归一查表）。"""
    if node_type in ("pickup", "external_handover"):
        return _gate_for(building)
    return building_coords(building)


def ensure_user(db, name: str, phone: str, role: str, dorm_building: str = "", dorm_room: str = ""):
    user = db.scalar(select(models.User).where(models.User.phone == phone))
    if user is None:
        user, _ = auth_service.register(
            db, name=name, phone=phone, email=f"{phone}@test.com", password=PASSWORD, role=role
        )
    else:
        # 已有账号：同步姓名与角色凭据（演示库里的骑手账号改为配送岗位）
        user.name = name
        for cred in list(user.credentials):
            if cred.role != role:
                db.delete(cred)
        db.flush()
        if not any(c.role == role for c in user.credentials):
            db.add(models.UserCredential(
                user_id=user.id, role=role,
                password_hash=auth_service._hash_password(PASSWORD),
            ))
    if dorm_building:
        user.dorm_building = dorm_building
        user.dorm_room = dorm_room
    db.commit()
    db.refresh(user)
    return user


def _draw_photo(path: Path, order_no: str, room: str) -> bytes:
    """生成一张带单号与寝室号的正常交接图，返回图片字节。"""
    im = Image.new("RGB", (480, 360), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 480, 90], fill=(224, 240, 255))
    d.text((20, 36), f"外卖单号 {order_no}", fill=(15, 23, 42))
    d.rectangle([30, 140, 200, 260], fill=(72, 138, 72))
    d.rectangle([230, 140, 400, 260], fill=(214, 158, 84))
    d.text((30, 290), f"寝室 {room}", fill=(15, 23, 42))
    d.text((30, 320), "校外交接点", fill=(100, 116, 139))
    im.save(path, "PNG")
    return path.read_bytes()


def _black_photo(path: Path) -> bytes:
    im = Image.new("RGB", (480, 360), (0, 0, 0))
    im.save(path, "PNG")
    return path.read_bytes()


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # 清空业务数据（按外键依赖顺序）；users 与凭据保留
        for model in [
            models.NotificationUserState,
            models.Notification,
            models.PhotoRecord,
            models.DeliveryNode,
            models.Anomaly,
            models.NotificationSubscription,
            models.VehicleTrip,
            models.StaffShift,
            models.Order,
        ]:
            db.query(model).delete()
        db.commit()

        students = [
            ensure_user(db, name, phone, "student", dorm, room)
            for name, phone, dorm, room in STUDENTS
        ]
        riders = [ensure_user(db, name, phone, role) for name, phone, role in DELIVERY_STAFF]

        rows = [
            # (状态, 学生索引, 订单里的楼栋写法, 配送岗位索引, 商家, 餐品, 是否绕过归一)
            ("pending", 0, "致远居一栋", 0, "川味小馆", "麻辣香锅+米饭", True),
            ("pending", 1, "致远居2栋", 1, "兰州拉面", "牛肉拉面+煎蛋", False),
            ("picked", 2, "致远居 3 号楼", 0, "沙县小吃", "鸡腿饭+例汤", True),
            ("handover", 0, "致远居1栋", 0, "麦当劳", "巨无霸套餐", False),
            ("handover", 1, "致远居二栋", 1, "真功夫", "香菇滑鸡饭", True),
            ("in_campus", 2, "致远居3栋", 0, "必胜客", "夏威夷披萨", False),
            ("arrived_site", 0, "致远居一栋", 1, "华莱士", "香辣鸡腿堡", True),
            ("dorm_delivery", 1, "致远居2栋", 1, "老北京炸酱面", "炸酱面+北冰洋", False),
            ("delivered", 2, "致远居3栋", 0, "黄焖鸡米饭", "黄焖鸡+可乐", False),
            ("delivered", 0, "致远居1栋", 0, "冒菜", "素冒菜+米饭", False),
            ("delivered", 1, "致远居2栋", 1, "石锅拌饭", "牛肉石锅拌饭", False),
            ("abnormal", 2, "致远居3栋", 0, "麻辣烫", "麻辣烫+冰红茶", False),
        ]

        stamp = datetime.now().strftime("%m%d%H%M")
        # 学生的校外交接地址按门分布：调度据此按最近门分车次（演示多门路线规划）
        student_gates = {0: "西门", 1: "西北门", 2: "一号门"}
        orders: list[models.Order] = []
        for i, (status, sidx, dorm_raw, ridx, vendor, food, raw_write) in enumerate(rows, 1):
            student = students[sidx]
            rider = riders[ridx]

            # 订单坐标 = 学生填的校外交接点（决定就近分配哪个校门）；轨迹节点坐标另按楼栋计算
            lon, lat = GATES[student_gates[sidx]]
            base_building = dorm_raw
            order_no = f"FW{stamp}{i:03d}"
            created = datetime.now() - timedelta(minutes=90 - i * 4)

            if raw_write:
                # 绕过归一直接入库，模拟历史存量写法
                order = models.Order(
                    order_no=order_no,
                    customer_name=student.name,
                    customer_phone=student.phone,
                    dorm_building=dorm_raw,
                    dorm_room=student.dorm_room,
                    vendor_name=vendor,
                    food_items=food,
                    status=status,
                    source="manual",
                    longitude=lon,
                    latitude=lat,
                    rider_user_id=rider.id,
                    created_at=created,
                    expected_delivery_at=created + timedelta(minutes=90),
                    delivered_at=created if status == "delivered" else None,
                )
                db.add(order)
                db.flush()
            else:
                payload = schemas.OrderCreate(
                    order_no=order_no,
                    customer_name=student.name,
                    customer_phone=student.phone,
                    dorm_building=dorm_raw,
                    dorm_room=student.dorm_room,
                    vendor_name=vendor,
                    food_items=food,
                    source="manual",
                    longitude=lon,
                    latitude=lat,
                    expected_delivery_at=created + timedelta(minutes=90),
                )
                order = order_service.create_order(db, payload, rider_user_id=rider.id)
                # OrderCreate 不含 status，建单后按演示目标补状态（轨迹节点在下方统一生成）
                order.status = status
                if status == "delivered":
                    order.delivered_at = created
                db.flush()
            orders.append(order)

            idx = ORDER_STATUS_FLOW.index(status) if status in ORDER_STATUS_FLOW else 0
            t = created
            for k, s in enumerate(ORDER_STATUS_FLOW[1 : idx + 1], 1):
                node_type = STATUS_TO_NODE[s]
                t = t + timedelta(minutes=6 * k)
                nlon, nlat = _node_coords(base_building, node_type)
                db.add(
                    models.DeliveryNode(
                        order_id=order.id,
                        node_type=node_type,
                        occurred_at=t,
                        longitude=nlon,
                        latitude=nlat,
                        courier_name=COURIERS[k % len(COURIERS)],
                        vehicle_id=VEHICLES[k % len(VEHICLES)],
                        note=f"{order_no} · {node_type}",
                    )
                )
        db.commit()

        # 订单录入通知：验证同一事件的三种角色文案
        for order in orders[:6]:
            rider = db.get(models.User, order.rider_user_id) if order.rider_user_id else None
            rider_name = rider.name if rider else ""
            notification_service.notify_for_order(
                db,
                order,
                "订单录入",
                f"订单 {order.order_no} 已录入",
                event_type="order_created",
                variants={
                    "admin": (
                        "订单录入",
                        f"订单 {order.order_no}（学生 {order.customer_name}，{order.dorm_building} {order.dorm_room}）已录入，骑手：{rider_name or '未指派'}",
                    ),
                    "driver": ("订单录入", f"你负责的订单 {order.order_no} 已成功录入，请及时取餐配送"),
                    "student": ("订单录入", f"你的订单 {order.order_no} 已由骑手 {rider_name or '平台'} 录入，将为你配送"),
                },
                include_rider=True,
            )

        # 配送进度通知
        for order in orders[2:8]:
            label = STATUS_TO_NODE.get(order.status, order.status)
            notification_service.notify_for_order(
                db,
                order,
                "配送进度更新",
                f"订单 {order.order_no} 当前状态：{label}",
                event_type="order_progress",
                variants={
                    "admin": ("配送进度更新", f"订单 {order.order_no}（学生 {order.customer_name}）当前状态：{label}"),
                    "driver": ("配送进度更新", f"你负责的订单 {order.order_no} 已推进至：{label}"),
                    "student": ("配送进度更新", f"你的订单 {order.order_no} 当前状态：{label}"),
                },
                include_rider=True,
            )

        # 节点照片：正常图（通过）+ 黑图（质量不通过 → 高风险预警）
        upload_dir = BASE / "static" / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        photo_targets = [
            (orders[3], "pickup", "normal"),
            (orders[7], "dorm_delivery", "black"),
        ]
        for order, node_type, kind in photo_targets:
            node = db.scalar(
                select(models.DeliveryNode)
                .where(models.DeliveryNode.order_id == order.id, models.DeliveryNode.node_type == node_type)
                .order_by(models.DeliveryNode.occurred_at.desc())
            )
            if node is None:
                continue
            fname = f"seed_{order.order_no}_{kind}.png"
            path = upload_dir / fname
            data = _black_photo(path) if kind == "black" else _draw_photo(path, order.order_no, order.dorm_room)
            status, result, reason = image_audit.audit_image(
                data, expected_order_no=order.order_no, expected_room=order.dorm_room
            )
            db.add(
                models.PhotoRecord(
                    order_id=order.id,
                    node_id=node.id,
                    file_path=f"uploads/{fname}",
                    audit_status=status,
                    audit_metrics=image_audit.analyze_image(data),
                    audit_result=result,
                    reject_reason=reason,
                    uploaded_at=datetime.now(),
                )
            )
            db.commit()
            label = PHOTO_AUDIT_STATUS_LABELS.get(status, status)
            title = PHOTO_AUDIT_TITLE_LABELS.get(status, "照片审核")
            detail = f"：{reason}" if reason else ""
            notification_service.notify(
                db, order.id, title,
                f"订单 {order.order_no} 节点照片{label}{detail}",
                target_role="admin", event_type="photo_audit",
            )
            if order.rider_user_id:
                notification_service.notify(
                    db, order.id, title,
                    f"你负责的订单 {order.order_no} 节点照片{label}{detail}",
                    target_user_id=order.rider_user_id, event_type="photo_audit",
                )
            db.refresh(order)
            risk_monitor_service.check_order_risk(db, order)

        # 异常：一条已闭环（含补偿）、一条核查中
        abnormal_order = orders[-1]
        anomaly = anomaly_service.report_anomaly(
            db,
            schemas.AnomalyCreate(
                order_id=abnormal_order.id,
                anomaly_type="lost",
                description="校外交接后未到寝，疑似在运输环节丢失",
                reported_by=abnormal_order.customer_name,
            ),
            reported_by_user_id=students[2].id,
            reported_role="student",
        )
        anomaly_service.locate_anomaly(db, anomaly.id)
        anomaly_service.compensate(db, anomaly.id)

        db.add(
            models.Anomaly(
                order_id=orders[-3].id,
                anomaly_type="not_delivered",
                reported_at=datetime.now() - timedelta(minutes=8),
                reported_by=orders[-3].customer_name,
                description="显示已到寝但本人未收到",
                status="investigating",
                handle_log=[{"action": "investigate", "operator": "配送员", "detail": "正在核查到寝交付记录"}],
            )
        )
        db.commit()

        # 人力分配 + 订阅
        for dorm, name, cnt in [("致远居1栋", "小马", 4), ("致远居2栋", "小何", 3), ("致远居3栋", "小杨", 2)]:
            db.add(
                models.StaffShift(
                    dorm_building=dorm, shift_time="晚班 17:00-21:00", courier_name=name,
                    order_count=cnt, time_window="17:00-21:00",
                )
            )
        db.add(models.NotificationSubscription(order_id=orders[-3].id, channel="app_push", contact=orders[-3].customer_name))
        db.commit()

        print("✅ 新演示数据已重建：")
        print(f"   订单 {db.query(models.Order).count()} 个（楼栋写法混用：致远居1栋 / 致远居一栋 / 致远居 3 号楼）")
        print(f"   轨迹节点 {db.query(models.DeliveryNode).count()} 条")
        print(f"   照片 {db.query(models.PhotoRecord).count()} 张（正常图 + 黑图）")
        print(f"   异常 {db.query(models.Anomaly).count()} 条")
        print(f"   通知 {db.query(models.Notification).count()} 条")
        print(f"   用户：配送岗位 {len(riders)} 名、学生 {len(students)} 名（密码统一 {PASSWORD}）")
        print("   学生账号：" + "、".join(f"{s.name}/{s.phone}" for s in students))
        print("   配送岗位账号：" + "、".join(f"{r.name}/{r.phone}" for r in riders))
        print("   内置管理员：13800000000 / Admin123")
    finally:
        db.close()


if __name__ == "__main__":
    main()