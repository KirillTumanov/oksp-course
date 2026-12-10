import os
import time
from datetime import date, datetime, time as datetime_time, timedelta

from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from app import models
from app.auth import check_credentials, require_user
from app.cache import (
    get_cached_slots,
    invalidate_slots_cache,
    set_cached_slots,
    slots_cache_key,
)
from app.database import (
    Base,
    engine,
    get_db,
    start_db_profile,
    stop_db_profile,
)


Base.metadata.create_all(bind=engine)

app = FastAPI(title="Appointment Service")

templates = Jinja2Templates(directory="app/templates")

app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SESSION_SECRET", "change-me"),
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    if not check_credentials(username, password):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
        )

    request.session["user"] = username

    return {
        "status": "ok",
        "user": username,
    }


@app.post("/logout")
def logout(request: Request):
    request.session.clear()

    return {
        "status": "ok",
    }


@app.get("/api/services")
def list_services(
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)

    rows = db.scalars(
        select(models.Service)
        .order_by(models.Service.id)
    ).all()

    return [
        {
            "id": row.id,
            "name": row.name,
            "duration_minutes": row.duration_minutes,
        }
        for row in rows
    ]


@app.get("/api/slots")
def list_slots(
    request: Request,
    service_id: int,
    specialist_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    require_user(request)

    key = slots_cache_key(service_id, specialist_id, date_from, date_to)
    cached = get_cached_slots(key)
    if cached is not None:
        return cached

    service = db.get(models.Service, service_id)

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Service not found",
        )

    query = select(models.Slot).where(
        models.Slot.is_available.is_(True),
        models.Slot.duration_minutes >= service.duration_minutes,
    )
    if specialist_id is not None:
        query = query.where(models.Slot.specialist_id == specialist_id)
    if date_from is not None:
        query = query.where(
            models.Slot.starts_at >= datetime.combine(date_from, datetime_time.min)
        )
    if date_to is not None:
        query = query.where(
            models.Slot.starts_at <= datetime.combine(date_to, datetime_time.max)
        )

    rows = db.scalars(
        query.order_by(models.Slot.starts_at).limit(100)
    ).all()

    slots = [
        {
            "id": row.id,
            "specialist_id": row.specialist_id,
            "starts_at": row.starts_at,
            "duration_minutes": row.duration_minutes,
        }
        for row in rows
    ]
    slots = jsonable_encoder(slots)
    set_cached_slots(key, slots)
    return slots


@app.get("/api/appointments")
def list_appointments(
    request: Request,
    page: int = 1,
    size: int = 20,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    require_user(request)

    if page < 1 or size < 1 or size > 100:
        raise HTTPException(
            status_code=422,
            detail="Invalid pagination",
        )

    query = select(models.Appointment)

    if status:
        query = query.where(
            models.Appointment.status == status
        )

    total_query = (
        select(func.count())
        .select_from(query.subquery())
    )

    total = db.scalar(total_query) or 0

    rows = db.scalars(
        query
        .order_by(models.Appointment.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    return {
        "items": [
            {
                "id": row.id,
                "slot_id": row.slot_id,
                "service_id": row.service_id,
                "client_name": row.client_name,
                "status": row.status,
                "created_at": row.created_at,
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@app.get("/api/appointments/{appointment_id}")
def get_appointment(
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)

    row = db.get(
        models.Appointment,
        appointment_id,
    )

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Appointment not found",
        )

    return {
        "id": row.id,
        "client_name": row.client_name,
        "status": row.status,
        "service": {
            "id": row.service.id,
            "name": row.service.name,
            "duration_minutes": row.service.duration_minutes,
        },
        "slot": {
            "id": row.slot.id,
            "specialist_id": row.slot.specialist_id,
            "starts_at": row.slot.starts_at,
            "duration_minutes": row.slot.duration_minutes,
        },
    }


@app.post("/api/appointments", status_code=201)
def create_appointment(
    request: Request,
    slot_id: int = Form(...),
    service_id: int = Form(...),
    client_name: str = Form(...),
    db: Session = Depends(get_db),
):
    require_user(request)

    slot = db.scalar(
        select(models.Slot)
        .where(models.Slot.id == slot_id)
        .with_for_update()
    )

    service = db.get(
        models.Service,
        service_id,
    )

    if slot is None:
        raise HTTPException(
            status_code=404,
            detail="Slot not found",
        )

    if service is None:
        raise HTTPException(
            status_code=404,
            detail="Service not found",
        )

    if not slot.is_available:
        raise HTTPException(
            status_code=409,
            detail="Slot is already booked",
        )

    if slot.duration_minutes < service.duration_minutes:
        raise HTTPException(
            status_code=409,
            detail="Slot is too short for selected service",
        )

    new_start = slot.starts_at
    new_end = (
        new_start
        + timedelta(
            minutes=service.duration_minutes
        )
    )

    existing_appointments = db.scalars(
        select(models.Appointment)
        .join(models.Slot)
        .where(
            models.Slot.specialist_id
            == slot.specialist_id,
            models.Appointment.status
            == "active",
        )
    ).all()

    for existing in existing_appointments:
        existing_start = existing.slot.starts_at

        existing_end = (
            existing_start
            + timedelta(
                minutes=existing.service.duration_minutes
            )
        )

        if (
            new_start < existing_end
            and existing_start < new_end
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Appointment overlaps "
                    "another appointment"
                ),
            )

    appointment = models.Appointment(
        slot_id=slot.id,
        service_id=service.id,
        client_name=client_name,
        status="active",
    )

    slot.is_available = False

    db.add(appointment)
    db.commit()
    invalidate_slots_cache()
    db.refresh(appointment)

    return {
        "id": appointment.id,
        "status": appointment.status,
    }


@app.post(
    "/api/appointments/{appointment_id}/cancel"
)
def cancel_appointment(
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)

    appointment = db.get(
        models.Appointment,
        appointment_id,
    )

    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail="Appointment not found",
        )

    if appointment.status == "cancelled":
        raise HTTPException(
            status_code=409,
            detail="Appointment already cancelled",
        )

    appointment.status = "cancelled"
    appointment.slot.is_available = True

    db.commit()
    invalidate_slots_cache()

    return {
        "status": "cancelled",
    }


@app.get("/api/summary")
def summary(
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)

    total, cancelled = db.execute(
        select(
            func.count(),
            func.count().filter(
                models.Appointment.status == "cancelled"
            ),
        ).select_from(models.Appointment)
    ).one()

    cancellation_rate = (
        cancelled / total
        if total
        else 0
    )

    specialists = db.execute(
        select(
            models.Specialist.id,
            models.Specialist.name,
            func.count(
                models.Appointment.id
            ).label("appointments"),
        )
        .join(
            models.Slot,
            models.Slot.specialist_id
            == models.Specialist.id,
        )
        .outerjoin(
            models.Appointment,
            models.Appointment.slot_id
            == models.Slot.id,
        )
        .group_by(
            models.Specialist.id,
            models.Specialist.name,
        )
        .order_by(
            models.Specialist.id
        )
    ).all()

    return {
        "total_appointments": total,
        "cancelled_appointments": cancelled,
        "cancellation_rate": cancellation_rate,
        "specialists": [
            {
                "id": row.id,
                "name": row.name,
                "appointments": row.appointments,
            }
            for row in specialists
        ],
    }
@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    if request.session.get("user"):
        return RedirectResponse(
            "/web/appointments",
            status_code=302,
        )

    return RedirectResponse(
        "/web/login",
        status_code=302,
    )


@app.get("/web/login", response_class=HTMLResponse)
def web_login_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={},
    )


@app.post("/web/login")
def web_login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
):
    if not check_credentials(username, password):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
        )

    request.session["user"] = username

    return RedirectResponse(
        "/web/appointments",
        status_code=303,
    )


@app.get(
    "/web/appointments",
    response_class=HTMLResponse,
)
def web_appointments(
    request: Request,
    page: int = 1,
    size: int = 20,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    if not request.session.get("user"):
        return RedirectResponse(
            "/web/login",
            status_code=302,
        )

    query = select(models.Appointment)

    if status:
        query = query.where(
            models.Appointment.status == status
        )

    total = (
        db.scalar(
            select(func.count())
            .select_from(query.subquery())
        )
        or 0
    )

    appointments = db.scalars(
        query
        .order_by(models.Appointment.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()

    return templates.TemplateResponse(
        request=request,
        name="appointments.html",
        context={
            "appointments": appointments,
            "total": total,
            "page": page,
            "size": size,
            "status": status,
        },
    )


@app.get(
    "/web/appointments/{appointment_id}",
    response_class=HTMLResponse,
)
def web_appointment(
    appointment_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    if not request.session.get("user"):
        return RedirectResponse(
            "/web/login",
            status_code=302,
        )

    appointment = db.get(
        models.Appointment,
        appointment_id,
    )

    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail="Appointment not found",
        )

    return templates.TemplateResponse(
        request=request,
        name="appointment.html",
        context={
            "appointment": appointment,
        },
    )


@app.get(
    "/web/summary",
    response_class=HTMLResponse,
)
def web_summary(
    request: Request,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    if not request.session.get("user"):
        return RedirectResponse(
            "/web/login",
            status_code=302,
        )

    filters = []
    if date_from:
        filters.append(
            models.Slot.starts_at >= datetime.combine(date_from, datetime_time.min)
        )
    if date_to:
        filters.append(
            models.Slot.starts_at <= datetime.combine(date_to, datetime_time.max)
        )

    total_query = (
        select(func.count())
        .select_from(models.Appointment)
        .join(
            models.Slot,
            models.Appointment.slot_id == models.Slot.id,
        )
    )
    if filters:
        total_query = total_query.where(*filters)
    total = db.scalar(total_query) or 0

    cancelled_query = (
        select(func.count())
        .select_from(models.Appointment)
        .join(
            models.Slot,
            models.Appointment.slot_id == models.Slot.id,
        )
        .where(models.Appointment.status == "cancelled")
    )
    if filters:
        cancelled_query = cancelled_query.where(*filters)
    cancelled = db.scalar(cancelled_query) or 0

    cancellation_rate = (
        round(cancelled / total * 100, 2)
        if total
        else 0
    )

    specialists_query = (
        select(
            models.Specialist.id,
            models.Specialist.name,
            func.count(models.Appointment.id).label("appointments"),
        )
        .join(
            models.Slot,
            models.Slot.specialist_id == models.Specialist.id,
        )
        .outerjoin(
            models.Appointment,
            models.Appointment.slot_id == models.Slot.id,
        )
    )
    if filters:
        specialists_query = specialists_query.where(*filters)
    specialists_query = (
        specialists_query
        .group_by(
            models.Specialist.id,
            models.Specialist.name,
        )
        .order_by(models.Specialist.id)
    )
    specialists = db.execute(specialists_query).all()

    return templates.TemplateResponse(
        request=request,
        name="summary.html",
        context={
            "total": total,
            "cancelled": cancelled,
            "cancellation_rate": cancellation_rate,
            "specialists": specialists,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


def _profile_operation(operation, callback):
    started = time.perf_counter()
    start_db_profile()
    try:
        callback()
    finally:
        profile = stop_db_profile()
    total_ms = (time.perf_counter() - started) * 1000
    return {
        "operation": operation,
        "total_ms": total_ms,
        "db_ms": profile["db_ms"],
        "code_ms": total_ms - profile["db_ms"],
        "queries": profile["queries"],
    }


@app.get("/profile/appointments")
def profile_appointments(
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)
    return _profile_operation(
        "GET /api/appointments",
        lambda: list_appointments(request, page=1, size=20, db=db),
    )


@app.get("/profile/slots")
def profile_slots(
    request: Request,
    service_id: int = 1,
    specialist_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    require_user(request)
    return _profile_operation(
        "GET /api/slots",
        lambda: list_slots(
            request,
            service_id=service_id,
            specialist_id=specialist_id,
            date_from=date_from,
            date_to=date_to,
            db=db,
        ),
    )


@app.get("/profile/summary")
def profile_summary(
    request: Request,
    db: Session = Depends(get_db),
):
    require_user(request)
    return _profile_operation(
        "GET /api/summary",
        lambda: summary(request, db=db),
    )
