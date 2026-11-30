"""统筹调度路由。仅管理员可访问（调度数据含全部订单的车次与人力分配）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..security import parse_token
from ..services import dispatch_service

router = APIRouter(prefix="/api/dispatch", tags=["dispatch"])


def _require_admin(x_auth_token: str | None) -> tuple[int, str]:
    current = parse_token(x_auth_token)
    if not current:
        raise HTTPException(401, "未登录或登录已过期")
    if current[1] != "admin":
        raise HTTPException(403, "仅管理员可访问该接口")
    return current


@router.post("/plan")
def plan(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    plan = dispatch_service.plan_dispatch(db)
    dispatch_service.persist_plan(db, plan)
    return plan


@router.get("/plan")
def get_plan(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    return dispatch_service.plan_dispatch(db)


@router.get("/trips")
def trips(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    rows = dispatch_service.latest_trips(db)
    return [
        {
            "id": t.id,
            "trip_no": t.trip_no,
            "scheduled_at": t.scheduled_at.isoformat(),
            "driver_name": t.driver_name,
            "capacity": t.capacity,
            "load": t.load,
            "route": t.route,
            "order_ids": t.order_ids,
            "status": t.status,
        }
        for t in rows
    ]


@router.get("/staff")
def staff(x_auth_token: str | None = Header(None), db: Session = Depends(get_db)):
    _require_admin(x_auth_token)
    rows = dispatch_service.latest_staff(db)
    return [
        {
            "id": s.id,
            "dorm_building": s.dorm_building,
            "courier_name": s.courier_name,
            "order_count": s.order_count,
            "time_window": s.time_window,
        }
        for s in rows
    ]