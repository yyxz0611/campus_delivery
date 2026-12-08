"""业务常量：节点类型、订单状态、异常状态等中英文映射。"""
from __future__ import annotations

# 配送侧角色（骑手 / 运输车驾驶员 / 楼下站点人员）——共享订单写权限与轨迹可见性
DELIVERY_ROLES = ("driver", "station")

NODE_TYPES = [
    "pickup",
    "external_handover",
    "internal_transport",
    "site_arrival",
    "dorm_delivery",
    "completed",
]

NODE_LABELS = {
    "pickup": "商家取餐",
    "external_handover": "校外交接",
    "internal_transport": "校内运输",
    "site_arrival": "到达楼下站点",
    "dorm_delivery": "到寝交付",
    "completed": "配送完成",
}

# 订单状态流转顺序（索引越大越靠后）
ORDER_STATUS_FLOW = ["pending", "picked", "handover", "in_campus", "arrived_site", "dorm_delivery", "delivered"]

ORDER_LABELS = {
    "pending": "待配送",
    "picked": "已取餐",
    "handover": "已交接",
    "in_campus": "校内运输中",
    "arrived_site": "已达楼下站点",
    "dorm_delivery": "配送中",
    "delivered": "已到寝完成",
    "cancelled": "已取消",
    "abnormal": "异常",
}

ANOMALY_TYPES = {
    "lost": "外卖丢失",
    "not_delivered": "未配送到寝",
    "other": "其他（自定义）",
}

ANOMALY_STATUS = {
    "pending": "待处理",
    "investigating": "核查中",
    "located": "已定位环节",
    "compensated": "已补偿",
    "resolved": "已解决",
}

# 订单状态 -> 轨迹节点类型
STATUS_TO_NODE = {
    "picked": "pickup",
    "handover": "external_handover",
    "in_campus": "internal_transport",
    "arrived_site": "site_arrival",
    "dorm_delivery": "dorm_delivery",
    "delivered": "completed",
}

# 需要拍照上传的关键节点
PHOTO_REQUIRED_NODES = {"external_handover", "dorm_delivery"}

# 照片审核结论文案：正文用状态标签，标题用完整标题（避免「照片审核审核不通过」重复）
PHOTO_AUDIT_STATUS_LABELS = {"passed": "通过", "pending": "待人工复核", "rejected": "审核不通过"}
PHOTO_AUDIT_TITLE_LABELS = {"passed": "照片审核通过", "pending": "照片审核待复核", "rejected": "照片审核不通过"}

CHANNELS = {"app_push": "APP推送", "sms": "短信", "inapp": "站内消息"}
# 通知事件类型：用于按业务维度做可见性与文案区分
NOTIFICATION_EVENTS = {
    "order_created": "订单录入",
    "order_progress": "配送进度",
    "photo_audit": "照片审核",
    "anomaly_report": "异常上报",
    "anomaly_handling": "异常处理",
    "compensation": "补偿发放",
    "risk_alert": "风险预警",
    "system": "系统消息",
}