"""消息中心按身份隔离与分角色文案回归测试（直接调用服务层，不经 HTTP）。"""
import pytest

from app import schemas
from app.database import SessionLocal
from app.services import auth_service, notification_service, order_service


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _mk_order(db, order_no, customer_name, dorm_building, dorm_room, rider_user_id=None):
    payload = schemas.OrderCreate(
        order_no=order_no, customer_name=customer_name, dorm_building=dorm_building,
        dorm_room=dorm_room, vendor_name="老王炒饭", food_items="炒饭",
    )
    return order_service.create_order(db, payload, rider_user_id=rider_user_id)


def _mk_user(db, name, phone, role, dorm_building="", dorm_room=""):
    user, _ = auth_service.register(db, name=name, phone=phone, email=f"{phone}@test.com",
                                    password="Pass1234", role=role)
    if dorm_building:
        user.dorm_building = dorm_building
        user.dorm_room = dorm_room
        db.commit()
    return user


def test_same_event_has_role_specific_content(db):
    student = _mk_user(db, "通知学生", "13600000001", "student", "梅园1栋", "512")
    rider = _mk_user(db, "通知配送员", "13600000002", "driver")
    order = _mk_order(db, "FWNOTI001", "通知学生", "梅园1栋", "512", rider_user_id=rider.id)

    notification_service.notify_for_order(
        db, order, "订单录入", "默认文案",
        event_type="order_created",
        variants={
            "admin": ("订单录入", "管理员视角：订单 FWNOTI001 由学生 通知学生 与骑手 通知配送员 录入"),
            "driver": ("订单录入", "配送车视角：你的订单 FWNOTI001 已成功录入"),
            "student": ("订单录入", "学生视角：骑手 通知配送员 录入了你的订单 FWNOTI001"),
        },
        include_rider=True,
    )

    admin_hist = notification_service.history(db, role="admin", user_id=0)
    rider_hist = notification_service.history(db, role="driver", user_id=rider.id)
    student_hist = notification_service.history(db, role="student", user_id=student.id)

    assert any("管理员视角" in n["content"] for n in admin_hist)
    assert any("配送车视角" in n["content"] for n in rider_hist)
    assert any("学生视角" in n["content"] for n in student_hist)

    student_contents = " ".join(n["content"] for n in student_hist)
    assert "管理员视角" not in student_contents
    assert "配送车视角" not in student_contents
    rider_contents = " ".join(n["content"] for n in rider_hist)
    assert "学生视角" not in rider_contents


def test_student_cannot_see_photo_audit(db):
    student = _mk_user(db, "审图学生", "13600000003", "student", "梅园1栋", "512")
    rider = _mk_user(db, "审图配送员", "13600000004", "driver")
    order = _mk_order(db, "FWNOTI002", "审图学生", "梅园1栋", "512", rider_user_id=rider.id)

    notification_service.notify(db, order.id, "照片审核审核不通过", "管理员可见",
                                target_role="admin", event_type="photo_audit")
    notification_service.notify(db, order.id, "照片审核审核不通过", "骑手可见",
                                target_user_id=rider.id, event_type="photo_audit")

    student_hist = notification_service.history(db, role="student", user_id=student.id)
    assert not any("照片审核" in n["title"] for n in student_hist)

    rider_hist = notification_service.history(db, role="driver", user_id=rider.id)
    assert any("照片审核" in n["title"] for n in rider_hist)

    admin_hist = notification_service.history(db, role="admin", user_id=0)
    assert any("照片审核" in n["title"] for n in admin_hist)


def test_rider_only_sees_own_order_notifications(db):
    rider_a = _mk_user(db, "配送员甲", "13600000005", "driver")
    rider_b = _mk_user(db, "配送员乙", "13600000006", "driver")
    order_a = _mk_order(db, "FWNOTI003A", "学生甲", "梅园1栋", "512", rider_user_id=rider_a.id)
    order_b = _mk_order(db, "FWNOTI003B", "学生乙", "竹园1栋", "503", rider_user_id=rider_b.id)

    notification_service.notify(db, order_a.id, "A单专属消息", "A", target_role="driver")
    notification_service.notify(db, order_b.id, "B单专属消息", "B", target_role="driver")

    hist_a = notification_service.history(db, role="driver", user_id=rider_a.id)
    titles = [n["title"] for n in hist_a]
    assert "A单专属消息" in titles
    assert "B单专属消息" not in titles


def test_student_not_broadcast_when_student_not_found(db):
    other_student = _mk_user(db, "无关学生", "13600000007", "student", "竹园2栋", "601")
    order = _mk_order(db, "FWNOTI004", "查无此人", "梅园9栋", "999")

    notification_service.notify_for_order(db, order, "订单录入", "订单 FWNOTI004 已录入",
                                          event_type="order_created")

    hist = notification_service.history(db, role="student", user_id=other_student.id)
    assert not any("FWNOTI004" in n["content"] for n in hist)


def test_history_filters_before_limit(db):
    student = _mk_user(db, "限流学生", "13600000008", "student", "梅园1栋", "512")
    order = _mk_order(db, "FWNOTI005", "限流学生", "梅园1栋", "512")

    for i in range(60):
        notification_service.notify(db, order.id, f"他人消息{i}", "x", target_role="admin")
    notification_service.notify(db, order.id, "我的消息", "y", target_user_id=student.id)

    hist = notification_service.history(db, limit=5, role="student", user_id=student.id)
    assert [n["title"] for n in hist] == ["我的消息"]