"""鉴权收口回归测试：逐个接口验证「越权应被拒绝」。

沙箱环境禁用本地 socket，TestClient 与 asyncio 均不可用，因此直接调用路由函数：
路由的鉴权判定写在函数体内（与 orders / anomalies 等既有风格一致），
HTTP 层与直接调用行为完全一致，断言 HTTPException.status_code 即为接口返回码。
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import models, schemas
from app.database import Base, SessionLocal, engine
from app.routers import admin as admin_router
from app.routers import anomalies as anomalies_router
from app.routers import dispatch as dispatch_router
from app.routers import notifications as notif_router
from app.routers import orders as orders_router
from app.routers import photos as photos_router
from app.routers import tracking as tracking_router
from app.security import make_token
from app.services import auth_service, order_service

Base.metadata.create_all(bind=engine)


@pytest.fixture(scope="module")
def ctx():
    db = SessionLocal()
    suffix = "8998"

    admin = db.query(models.User).filter(models.User.phone == "13800000000").first()
    assert admin is not None, "内置管理员不存在"

    def mk(name, phone, role, building="", room=""):
        user = db.query(models.User).filter(models.User.phone == phone).first()
        if user is None:
            user, _ = auth_service.register(
                db, name=name, phone=phone, email=f"{phone}@test.com",
                password="Pass1234", role=role,
            )
        if building:
            user.dorm_building = building
            user.dorm_room = room
        db.commit()
        db.refresh(user)
        return user

    rider = mk("闸配送员甲", f"139{suffix}0001", "driver")
    rider_b = mk("闸配送员乙", f"139{suffix}0002", "driver")
    student = mk("闸学生甲", f"139{suffix}0003", "student", "致远居一栋", "512")
    student_b = mk("闸学生乙", f"139{suffix}0004", "student", "竹园2栋", "601")

    def mk_order(order_no, customer_name, building, room, rider_id=None):
        payload = schemas.OrderCreate(
            order_no=order_no, customer_name=customer_name, dorm_building=building,
            dorm_room=room, vendor_name="闸门商家", food_items="闸门餐品",
        )
        return order_service.create_order(db, payload, rider_user_id=rider_id)

    own = mk_order("FWGATE001", student.name, "致远居1栋", "512", rider.id)
    other = mk_order("FWGATE002", student_b.name, "竹园2栋", "601", rider_b.id)

    photo = models.PhotoRecord(
        order_id=other.id, node_id=None, file_path="uploads/gate.png",
        audit_status="passed", audit_metrics={}, audit_result={}, reject_reason="",
    )
    db.add(photo)
    db.commit()
    db.refresh(photo)

    anomaly = models.Anomaly(
        order_id=own.id, anomaly_type="lost", reported_at=None,
        reported_by=student.name, description="闸门测试异常", status="pending", handle_log=[],
    )
    db.add(anomaly)
    db.commit()
    db.refresh(anomaly)

    def order_patch(order_id):
        return lambda token: _call(
            orders_router.update_status, order_id,
            schemas.OrderStatusUpdate(status="picked"), token=token, db=db,
        )

    calls = {
        # 订单
        "orders_list": lambda token: _call(orders_router.list_orders, token=token, db=db),
        "order_detail": lambda token, oid=other.id: _call(orders_router.get_order, oid, token=token, db=db),
        "order_patch": order_patch(own.id),
        # 轨迹
        "track_traj": lambda token, oid=other.id: _call(tracking_router.trajectory, oid, token=token, db=db),
        "track_traj_own": lambda token, oid=own.id: _call(tracking_router.trajectory, oid, token=token, db=db),
        "track_log": lambda token: _call(tracking_router.full_log, other.order_no, token=token, db=db),
        "track_log_own": lambda token: _call(tracking_router.full_log, own.order_no, token=token, db=db),
        "track_nodes": lambda token: _call(
            tracking_router.add_node,

            schemas.NodeCreate(order_id=own.id, node_type="pickup"), token=token, db=db,
        ),
        # 照片
        "photo_get": lambda token: _call(photos_router.get_photo, photo.id, token=token, db=db),
        "photo_upload": lambda token: _call(
            photos_router.upload_photo,
            photos_router.PhotoUpload(order_id=other.id, node_id=1, file_base64="eA=="),
            token=token, db=db,
        ),
        # 管理员
        "admin_users": lambda token: _call(admin_router.list_users, token=token, db=db),
        "admin_reset": lambda token: _call(
            admin_router.reset_password, student_b.id,
            schemas.AdminResetPasswordRequest(role="student", new_password="Pass1234"), token=token, db=db,
        ),
        "admin_delete": lambda token: _call(admin_router.delete_user, student_b.id, token=token, db=db),
        # 调度
        "dispatch_plan": lambda token: _call(dispatch_router.get_plan, token=token, db=db),
        "dispatch_trips": lambda token: _call(dispatch_router.trips, token=token, db=db),
        # 异常
        "anomaly_contacts": lambda token: _call(
            anomalies_router.contacts, anomaly.id, token=token, db=db
        ),
        "anomaly_compensate": lambda token: _call(
            anomalies_router.compensate, anomaly.id, token=token, db=db
        ),
        "anomaly_resolve": lambda token: _call(
            anomalies_router.resolve, anomaly.id, "已处理", token=token, db=db
        ),
        "anomaly_compensate": lambda token: _call(
            anomalies_router.compensate, anomaly.id, token=token, db=db
        ),
        "anomaly_resolve": lambda token: _call(
            anomalies_router.resolve, anomaly.id, "已处理", token=token, db=db
        ),
        "anomaly_check": lambda token: _call(anomalies_router.check_timeouts, token=token, db=db),
        # 通知
        "notif_subs": lambda token: _call(notif_router.subscriptions, token=token, db=db),
        "notif_test": lambda token: _call(notif_router.test_notify, token=token, db=db),
    }

    data = {
        "admin": admin, "driver": rider, "rider_b": rider_b,
        "student": student, "student_b": student_b,
        "own": own, "other": other, "calls": calls, "db": db,
    }
    yield data
    db.close()


def _call(fn, *args, token, db):
    """直接调用路由函数，返回 HTTP 状态码（成功 200）。"""
    try:
        fn(*args, x_auth_token=token, db=db)
        return 200
    except HTTPException as exc:
        return exc.status_code


def tok(user, role: str) -> str:
    return make_token(user.id, role)


ALL_CASES = [
    "orders_list", "order_detail", "order_patch",
    "track_traj", "track_log", "track_nodes",
    "photo_get", "photo_upload",
    "admin_users", "admin_reset", "admin_delete",
    "dispatch_plan", "dispatch_trips",
    "anomaly_contacts", "anomaly_compensate", "anomaly_resolve", "anomaly_check",
    "notif_subs", "notif_test",
]

ADMIN_ONLY_CASES = [
    "admin_users", "admin_reset", "admin_delete",
    "dispatch_plan", "dispatch_trips",
    "anomaly_contacts", "anomaly_compensate", "anomaly_resolve", "anomaly_check",
    "notif_test",
]

STUDENT_FORBIDDEN_CASES = [
    "order_detail", "order_patch",
    "track_traj", "track_log", "track_nodes",
    "photo_get", "photo_upload",
]


@pytest.mark.parametrize("target", ALL_CASES)
def test_requires_login(ctx, target):
    assert ctx["calls"][target](None) == 401


@pytest.mark.parametrize("target", ADMIN_ONLY_CASES)
def test_admin_only_rejects_student(ctx, target):
    assert ctx["calls"][target](tok(ctx["student"], "student")) == 403


@pytest.mark.parametrize("target", ADMIN_ONLY_CASES)
def test_admin_only_rejects_rider(ctx, target):
    assert ctx["calls"][target](tok(ctx["driver"], "driver")) == 403


@pytest.mark.parametrize("target", STUDENT_FORBIDDEN_CASES)
def test_student_cannot_touch_other_resources(ctx, target):
    assert ctx["calls"][target](tok(ctx["student"], "student")) == 403


def test_rider_cannot_patch_other_rider_order(ctx):
    assert ctx["calls"]["order_patch"](tok(ctx["rider_b"], "driver")) == 403


def test_rider_cannot_add_node_to_other_order(ctx):
    assert ctx["calls"]["track_nodes"](tok(ctx["rider_b"], "driver")) == 403


def test_owner_rider_can_patch_and_add_node(ctx):
    assert ctx["calls"]["order_patch"](tok(ctx["driver"], "driver")) == 200
    assert ctx["calls"]["track_nodes"](tok(ctx["driver"], "driver")) == 200


def test_student_can_read_own_order_and_tracking(ctx):
    own = ctx["own"]
    assert ctx["calls"]["order_detail"](tok(ctx["student"], "student")) == 403
    assert ctx["calls"]["track_traj_own"](tok(ctx["student"], "student")) == 200
    assert ctx["calls"]["track_log_own"](tok(ctx["student"], "student")) == 200


def test_admin_can_access_admin_apis(ctx):
    t = tok(ctx["admin"], "admin")
    assert ctx["calls"]["admin_users"](t) == 200
    assert ctx["calls"]["dispatch_plan"](t) == 200
    assert ctx["calls"]["anomaly_contacts"](t) == 200
    assert ctx["calls"]["notif_test"](t) == 200


def test_student_can_read_own_order_detail(ctx):
    """学生访问自己的订单详情应放行（楼栋写法不同也能匹配）。"""
    assert _call(
        orders_router.get_order, ctx["own"].id,
        token=tok(ctx["student"], "student"), db=ctx["db"],
    ) == 200