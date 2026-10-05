from datetime import datetime

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Appointment, Service, Slot, Specialist


client = TestClient(app)


def login():
    response = client.post(
        "/login",
        data={
            "username": "demo",
            "password": "demo",
        },
    )

    assert response.status_code == 200


def create_test_data():
    db = SessionLocal()

    specialist = Specialist(
        name="Тестовый специалист",
    )

    service = Service(
        name="Тестовая услуга",
        duration_minutes=30,
    )

    db.add(specialist)
    db.add(service)
    db.commit()

    db.refresh(specialist)
    db.refresh(service)

    slot1 = Slot(
        specialist_id=specialist.id,
        starts_at=datetime(2026, 12, 1, 10, 0),
        duration_minutes=60,
        is_available=True,
    )

    slot2 = Slot(
        specialist_id=specialist.id,
        starts_at=datetime(2026, 12, 1, 10, 0),
        duration_minutes=60,
        is_available=True,
    )

    db.add(slot1)
    db.add(slot2)
    db.commit()

    db.refresh(slot1)
    db.refresh(slot2)

    result = {
        "specialist_id": specialist.id,
        "service_id": service.id,
        "slot1_id": slot1.id,
        "slot2_id": slot2.id,
    }

    db.close()

    return result


def cleanup_test_data(data):
    db = SessionLocal()

    appointments = (
        db.query(Appointment)
        .filter(
            Appointment.slot_id.in_(
                [
                    data["slot1_id"],
                    data["slot2_id"],
                ]
            )
        )
        .all()
    )

    for appointment in appointments:
        db.delete(appointment)

    db.commit()

    for slot_id in [
        data["slot1_id"],
        data["slot2_id"],
    ]:
        slot = db.get(Slot, slot_id)

        if slot:
            db.delete(slot)

    db.commit()

    service = db.get(
        Service,
        data["service_id"],
    )

    if service:
        db.delete(service)

    specialist = db.get(
        Specialist,
        data["specialist_id"],
    )

    if specialist:
        db.delete(specialist)

    db.commit()
    db.close()


def test_unauthorized_request():
    fresh_client = TestClient(app)

    response = fresh_client.get(
        "/api/appointments"
    )

    assert response.status_code == 401


def test_login():
    response = client.post(
        "/login",
        data={
            "username": "demo",
            "password": "demo",
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_appointments_pagination():
    login()

    response = client.get(
        "/api/appointments?page=1&size=5"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["page"] == 1
    assert body["size"] == 5
    assert len(body["items"]) <= 5


def test_unknown_service():
    login()

    response = client.get(
        "/api/slots?service_id=999999"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Service not found"


def test_overlapping_appointment_rejected():
    login()

    data = create_test_data()

    try:
        first = client.post(
            "/api/appointments",
            data={
                "slot_id": data["slot1_id"],
                "service_id": data["service_id"],
                "client_name": "Тестовый клиент 1",
            },
        )

        assert first.status_code == 201

        second = client.post(
            "/api/appointments",
            data={
                "slot_id": data["slot2_id"],
                "service_id": data["service_id"],
                "client_name": "Тестовый клиент 2",
            },
        )

        assert second.status_code == 409
        assert (
            second.json()["detail"]
            == "Appointment overlaps another appointment"
        )

    finally:
        cleanup_test_data(data)


def test_cancel_returns_slot_to_free():
    login()

    data = create_test_data()

    try:
        created = client.post(
            "/api/appointments",
            data={
                "slot_id": data["slot1_id"],
                "service_id": data["service_id"],
                "client_name": "Тестовый клиент",
            },
        )

        assert created.status_code == 201

        appointment_id = created.json()["id"]

        cancelled = client.post(
            f"/api/appointments/{appointment_id}/cancel"
        )

        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

        db = SessionLocal()

        slot = db.get(
            Slot,
            data["slot1_id"],
        )

        assert slot.is_available is True

        db.close()

    finally:
        cleanup_test_data(data)