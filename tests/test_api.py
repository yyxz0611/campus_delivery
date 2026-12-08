"""核心业务端到端测试。"""
import base64
import io
import random

from PIL import Image, ImageDraw


def _png_b64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _normal_photo() -> str:
    im = Image.new("RGB", (320, 240), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 320, 80], fill=(220, 240, 255))
    d.text((20, 120), "FW2026092901", fill=(0, 0, 0))
    d.rectangle([20, 150, 140, 190], fill=(70, 130, 70))
    d.text((30, 160), "512", fill=(255, 255, 255))
    return _png_b64(im)


def _black_photo() -> str:
    return _png_b64(Image.new("RGB", (320, 240), (0, 0, 0)))


def _noise_photo() -> str:
    im = Image.new("RGB", (320, 240))
    px = im.load()
    for i in range(320):
        for j in range(240):
            px[i, j] = (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255))
    return _png_b64(im)


def _create_order(client, order_no="FW0001", building="梅园1栋"):
    return client.post("/api/orders", json={
        "order_no": order_no, "customer_name": "张三", "dorm_building": building,
        "dorm_room": "512", "vendor_name": "老王炒饭", "food_items": "炒饭",
    }).json()


def _login(client, phone, password):
    return client.post("/api/auth/login", json={"phone": phone, "password": password}).json()


def _admin_headers(client):
    u = _login(client, "13800000000", "Admin123")
    return {"X-Auth-Token": u["token"]}


def _register(client, name, phone, role, password="Pass1234"):
    return client.post("/api/auth/register", json={
        "name": name, "phone": phone, "email": f"{phone}@test.com",
        "password": password, "role": role,
    }).json()


def _make_node(client, order_id, status="handover"):
    client.patch(f"/api/orders/{order_id}/status", json={"status": status, "courier_name": "李四"})
    nodes = client.get(f"/api/tracking/{order_id}").json()
    return nodes[-1]["id"]


def _upload_photo(client, order_id, node_id, photo_b64, headers):
    return client.post("/api/photos/upload", json={
        "order_id": order_id, "node_id": node_id,
        "file_base64": photo_b64, "file_ext": "png",
    }, headers=headers)


def test_meta(client):
    r = client.get("/api/meta")
    assert r.status_code == 200
    assert "database" in r.json()
    assert r.json()["redis_mode"] == "in-memory"


def test_frontend_served(client):
    assert "校园外卖配送" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    assert client.get("/style.css").status_code == 200
    assert client.get("/vue.global.prod.js").status_code == 200


def test_order_flow_and_trajectory(client):
    o = _create_order(client)
    oid = o["id"]
    for st in ["picked", "handover", "in_campus", "arrived_site", "dorm_delivery", "delivered"]:
        r = client.patch(f"/api/orders/{oid}/status", json={"status": st, "courier_name": "李四"})
        assert r.status_code == 200

    nodes = client.get(f"/api/tracking/{oid}").json()
    assert len(nodes) == 6
    assert [n["node_type"] for n in nodes] == [
        "pickup", "external_handover", "internal_transport", "site_arrival", "dorm_delivery", "completed",
    ]


def test_photo_audit_black_rejected(client):
    o = _create_order(client, "FW0002")
    node_id = _make_node(client, o["id"])
    r = _upload_photo(client, o["id"], node_id, _black_photo(), _admin_headers(client))
    assert r.status_code == 200
    assert r.json()["audit_status"] == "rejected"
    assert r.json()["node_id"] == node_id


def test_photo_audit_noise_rejected(client):
    o = _create_order(client, "FW0003")
    node_id = _make_node(client, o["id"])
    r = _upload_photo(client, o["id"], node_id, _noise_photo(), _admin_headers(client))
    assert r.json()["audit_status"] == "rejected"


def test_photo_audit_normal_passed(client):
    o = _create_order(client, "FW0004")
    node_id = _make_node(client, o["id"])
    r = _upload_photo(client, o["id"], node_id, _normal_photo(), _admin_headers(client))
    assert r.json()["audit_status"] == "passed"


def test_photo_upload_requires_login(client):
    o = _create_order(client, "FWPH001")
    r = _upload_photo(client, o["id"], 1, _black_photo(), {})
    assert r.status_code == 401


def test_photo_upload_student_forbidden(client):
    student = _register(client, "学小生", "13900000001", "student")
    o = _create_order(client, "FWPH002")
    node_id = _make_node(client, o["id"])
    r = _upload_photo(client, o["id"], node_id, _black_photo(), {"X-Auth-Token": student["token"]})
    assert r.status_code == 403


def test_photo_upload_rider_only_own_orders(client):
    rider = _register(client, "骑小手", "13900000002", "driver")
    other = _create_order(client, "FWPH003")
    node_id = _make_node(client, other["id"])
    r = _upload_photo(client, other["id"], node_id, _black_photo(), {"X-Auth-Token": rider["token"]})
    assert r.status_code == 403

    own = client.post("/api/orders", json={
        "order_no": "FWPH003R", "customer_name": "李四", "dorm_building": "竹园1栋",
        "dorm_room": "503", "vendor_name": "小李拉面", "food_items": "拉面",
    }, headers={"X-Auth-Token": rider["token"]}).json()
    own_node = _make_node(client, own["id"])
    r2 = _upload_photo(client, own["id"], own_node, _normal_photo(), {"X-Auth-Token": rider["token"]})
    assert r2.status_code == 200


def test_photo_node_must_belong_to_order(client):
    admin = _admin_headers(client)
    o1 = _create_order(client, "FWPH004")
    n1 = _make_node(client, o1["id"])
    o2 = _create_order(client, "FWPH005")
    n2 = _make_node(client, o2["id"])
    r = _upload_photo(client, o1["id"], n2, _black_photo(), admin)
    assert r.status_code == 400
    r_ok = _upload_photo(client, o1["id"], n1, _black_photo(), admin)
    assert r_ok.status_code == 200


def test_high_risk_alert_and_dedup(client):
    admin = _admin_headers(client)
    o = _create_order(client, "FWPH006")
    n1 = _make_node(client, o["id"])
    r = _upload_photo(client, o["id"], n1, _black_photo(), admin)
    assert r.status_code == 200

    hist = client.get("/api/notifications/history?limit=50", headers=admin).json()
    alerts = [x for x in hist if x["title"].startswith("高风险订单预警") and o["order_no"] in x["title"]]
    assert len(alerts) == 1
    assert "黑图" in alerts[0]["content"]

    n2 = _make_node(client, o["id"], status="in_campus")
    _upload_photo(client, o["id"], n2, _black_photo(), admin)
    hist2 = client.get("/api/notifications/history?limit=50", headers=admin).json()
    alerts2 = [x for x in hist2 if x["title"].startswith("高风险订单预警") and o["order_no"] in x["title"]]
    assert len(alerts2) == 1


def test_high_risk_alert_not_visible_to_student(client):
    admin = _admin_headers(client)
    student = _register(client, "学小二", "13900000003", "student")
    o = _create_order(client, "FWPH006B")
    n1 = _make_node(client, o["id"])
    _upload_photo(client, o["id"], n1, _black_photo(), admin)

    s_hist = client.get("/api/notifications/history?limit=50", headers={"X-Auth-Token": student["token"]}).json()
    alerts = [x for x in s_hist if x["title"].startswith("高风险订单预警")]
    assert len(alerts) == 0


def test_unread_count_flow(client):
    admin = _admin_headers(client)
    before = client.get("/api/notifications/unread-count", headers=admin).json()["count"]

    o = _create_order(client, "FWPH007")
    n1 = _make_node(client, o["id"])
    _upload_photo(client, o["id"], n1, _black_photo(), admin)
    after = client.get("/api/notifications/unread-count", headers=admin).json()["count"]
    assert after > before

    client.post("/api/notifications/read-all", headers=admin)
    zero = client.get("/api/notifications/unread-count", headers=admin).json()["count"]
    assert zero == 0


def test_anomaly_flow(client):
    o = _create_order(client, "FW0005")
    r = client.post("/api/anomalies", json={
        "order_id": o["id"], "anomaly_type": "not_delivered", "reported_by": "张三",
    })
    aid = r.json()["id"]

    a = client.post(f"/api/anomalies/{aid}/locate").json()
    assert a["status"] == "located"

    a = client.post(f"/api/anomalies/{aid}/compensate").json()
    assert a["compensation_granted"] is True
    assert a["compensation_amount"] > 0


def test_dispatch_plan(client):
    for i in range(5):
        _create_order(client, f"FWDISP{i}", "梅园1栋" if i < 3 else "竹园1栋")
    # 将订单推进到校内运输状态，以纳入调度
    orders = client.get("/api/orders?keyword=FWDISP").json()
    for o in orders:
        client.patch(f"/api/orders/{o['id']}/status", json={"status": "handover"})
    plan = client.post("/api/dispatch/plan").json()
    assert plan["total_orders"] >= 5
    assert plan["vehicle_count"] >= 1
    assert len(plan["staff"]) >= 1