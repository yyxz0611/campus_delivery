"""Pydantic 请求/响应模型。"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


# ---- 登录/用户 ----
class LoginRequest(BaseModel):
    phone: str
    password: str


class RegisterRequest(BaseModel):
    name: str
    phone: str
    email: str
    password: str
    role: str  # rider / student（管理员不外置注册）


class UserOut(BaseModel):
    id: int
    name: str
    phone: str
    email: str
    role: str
    balance: float
    dorm_building: str = ""
    dorm_room: str = ""
    token: Optional[str] = None
    created_at: datetime
    last_login_at: Optional[datetime] = None


class SendCodeRequest(BaseModel):
    email: str


class ChangePasswordRequest(BaseModel):
    phone: str
    role: str
    old_password: str
    new_password: str


class UpdateProfileRequest(BaseModel):
    phone: str
    role: str
    password: str
    name: Optional[str] = None
    email: Optional[str] = None
    email_code: Optional[str] = None
    dorm_building: Optional[str] = None
    dorm_room: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    email: str
    code: str
    role: str
    new_password: str


class DeleteAccountRequest(BaseModel):
    password: str


class RechargeRequest(BaseModel):
    user_id: int
    amount: float
    description: str = ""


class AdminResetPasswordRequest(BaseModel):
    role: str
    new_password: str


# ---- 订单 ----
class OrderCreate(BaseModel):
    order_no: str
    customer_name: str
    customer_phone: str = ""
    dorm_building: str
    dorm_room: str
    vendor_name: str
    vendor_phone: str = ""
    food_items: str = ""
    source: str = "manual"  # 统一手动录入（OCR 自动录入已不在规划内）
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    expected_delivery_at: Optional[datetime] = None


class OrderBatchCreate(BaseModel):
    orders: list[OrderCreate]


class OrderOut(BaseModel):
    id: int
    order_no: str
    customer_name: str
    dorm_building: str
    dorm_room: str
    vendor_name: str
    food_items: str
    status: str
    source: str
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    created_at: datetime
    expected_delivery_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class OrderStatusUpdate(BaseModel):
    status: str
    courier_name: str = ""
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    location_source: str = "manual"  # 定位来源：browser / manual / ip / gnss
    indoor_building: str = ""  # 室内定位：楼栋（楼道内 GPS 失效，改用空间坐标）
    indoor_floor: str = ""
    indoor_room: str = ""
    note: str = ""
    location_only: bool = False
    photo_base64: str = ""   # 关键节点（校外交接 / 到寝交付）必传
    photo_ext: str = "jpg"


# ---- 轨迹 ----
class NodeOut(BaseModel):
    id: int
    node_type: str
    occurred_at: datetime
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    courier_name: str
    vehicle_id: str
    note: str

    model_config = {"from_attributes": True}


class NodeCreate(BaseModel):
    order_id: int
    node_type: str
    occurred_at: Optional[datetime] = None
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    courier_name: str = ""
    vehicle_id: str = ""
    note: str = ""


# ---- 照片 ----
class PhotoOut(BaseModel):
    id: int
    order_id: int
    node_id: Optional[int] = None
    file_path: str
    audit_status: str
    audit_metrics: dict
    audit_result: dict
    reject_reason: str

    model_config = {"from_attributes": True}


# ---- 异常 ----
class AnomalyCreate(BaseModel):
    order_id: int
    anomaly_type: str
    reported_by: str = ""
    description: str = ""


# ---- 楼道空间数据 ----
class BuildingFloorOut(BaseModel):
    """楼层骨架：楼栋 + 楼层 + 矢量路径（楼道 / 楼梯 / 出口 / 大厅）。"""

    id: int
    building: str
    floor: int
    skeleton: list = []
    functional_rooms: list = []
    source: str = ""
    verified: bool = False
    remark: str = ""

    model_config = {"from_attributes": True}


class RoomSpotOut(BaseModel):
    """寝室位置：楼栋 + 层 + 寝室号 → 归一化坐标 / 侧别 / 同侧序号 / 最近楼梯。"""

    id: int
    building: str
    floor: int
    room_no: str
    corridor: str = ""
    side: str = ""
    seq: int = 0
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    nearest_stair: str = ""
    tags: list = []

    model_config = {"from_attributes": True}


class AnomalyHandle(BaseModel):
    action: str
    operator: str = ""
    detail: str = ""


class AnomalyOut(BaseModel):
    id: int
    order_id: int
    anomaly_type: str
    reported_at: datetime
    reported_by: str
    description: str
    status: str
    located_node_type: Optional[str] = None
    handle_log: list
    compensation_granted: bool
    compensation_amount: float
    resolution: str

    model_config = {"from_attributes": True}


# ---- 调度 ----
class DispatchPlan(BaseModel):
    dorm_building: Optional[str] = None
    trips: list = Field(default_factory=list)
    staff: list = Field(default_factory=list)


# ---- 通知 ----
class SubscriptionCreate(BaseModel):
    order_id: Optional[int] = None
    channel: str = "app_push"
    contact: str = ""


class SubscriptionOut(BaseModel):
    id: int
    order_id: Optional[int] = None
    channel: str
    contact: str
    active: bool
    subscribed_at: datetime

    model_config = {"from_attributes": True}


class PingCreate(BaseModel):
    """位置心跳上报。"""

    latitude: float
    longitude: float
    accuracy: float | None = None
    source: str = "browser"


class AnomalyAdvance(BaseModel):
    """推进异常工单到下一阶段。"""

    to_stage: str
    verify_conclusion: str = ""
    attribution: str = ""
    close_summary: str = ""
    assignee_user_id: int | None = None
    evidence_note: str = ""


class FeedbackCreate(BaseModel):
    """提交反馈报修。"""

    title: str
    description: str = ""
    photos: list[dict] = []


class FeedbackHandle(BaseModel):
    """处理反馈报修。"""

    status: str = "resolved"
    handle_note: str = ""


class AnomalySettle(BaseModel):
    """协商结算：补偿受损方、扣罚责任方。"""

    amount: float
    target_user_id: int | None = None
    penalty_user_id: int | None = None
    note: str = ""


class AnomalyLocate(BaseModel):
    """管理员手动指定问题环节。"""

    node_type: str
    custom: str = ""
