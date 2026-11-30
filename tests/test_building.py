"""楼栋名归一与学生订单匹配回归测试。

直接调用服务层（不经 HTTP），避免 TestClient 对本地 socket 的依赖。
"""
import pytest

from app import models, schemas
from app.database import SessionLocal
from app.services import auth_service, order_service
from app.services.building_service import normalize_building, same_building


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def test_normalize_building_variants():
    assert normalize_building("梅园1栋") == "梅园1栋"
    assert normalize_building("梅园一栋") == "梅园1栋"
    assert normalize_building("梅园1号楼") == "梅园1栋"
    assert normalize_building("梅园 1 栋") == "梅园1栋"
    assert normalize_building("梅园1") == "梅园1栋"
    assert normalize_building("梅园") == "梅园"
    assert normalize_building("致远居十栋") == "致远居10栋"
    assert normalize_building("致远居二十栋") == "致远居20栋"
    assert normalize_building("") == ""
    assert normalize_building(None) == ""


def test_same_building():
    assert same_building("梅园一栋", "梅园1栋")
    assert same_building("梅园 1 号楼", "梅园1栋")
    assert not same_building("梅园1栋", "竹园1栋")


def test_order_building_is_normalized_on_create(db):
    payload = schemas.OrderCreate(
        order_no="FWBLD001", customer_name="张三", dorm_building="梅园一栋",
        dorm_room="512", vendor_name="老王炒饭", food_items="炒饭",
    )
    order = order_service.create_order(db, payload)
    assert order.dorm_building == "梅园1栋"


def test_batch_order_building_is_normalized(db):
    payload = schemas.OrderCreate(
        order_no="FWBLD003", customer_name="李四", dorm_building="竹园 2 号楼",
        dorm_room="503", vendor_name="小李拉面", food_items="拉面",
    )
    orders = order_service.batch_create(db, [payload])
    assert orders[0].dorm_building == "竹园2栋"


def test_student_sees_order_with_different_building_spelling(db):
    user, _ = auth_service.register(
        db, name="楼栋匹配生", phone="13700000001", email="13700000001@test.com",
        password="Pass1234", role="student",
    )
    # 学生资料里的楼栋用中文数字写法
    user.dorm_building = "梅园一栋"
    user.dorm_room = "512"
    db.commit()

    payload = schemas.OrderCreate(
        order_no="FWBLD002", customer_name="楼栋匹配生", dorm_building="梅园1栋",
        dorm_room="512", vendor_name="老王炒饭", food_items="炒饭",
    )
    order_service.create_order(db, payload)

    orders = order_service.list_orders(db, current=(user.id, "student"))
    assert any(o.order_no == "FWBLD002" for o in orders), [o.order_no for o in orders]


def test_student_profile_building_is_normalized(db):
    auth_service.register(
        db, name="归一资料生", phone="13700000002", email="13700000002@test.com",
        password="Pass1234", role="student",
    )
    user = auth_service.update_profile(
        db, "13700000002", "student", "Pass1234", "归一资料生", None, None,
        dorm_building="梅园 1 号楼", dorm_room="501",
    )
    assert user.dorm_building == "梅园1栋", user.dorm_building