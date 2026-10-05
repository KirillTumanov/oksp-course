import argparse
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import insert, text


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.database import SessionLocal
from app.models import Appointment, Service, Slot, Specialist


random.seed(42)


PROFILES = {
    "small": {
        "specialists": 10,
        "services": 10,
        "slots": 500,
        "appointments": 300,
    },
    "work": {
        "specialists": 200,
        "services": 30,
        "slots": 200_000,
        "appointments": 75_000,
    },
}


def chunks(items, size=5000):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def seed(profile_name: str):
    cfg = PROFILES[profile_name]
    db = SessionLocal()

    try:
        db.execute(
            text(
                """
                TRUNCATE TABLE
                    appointments,
                    slots,
                    services,
                    specialists
                RESTART IDENTITY CASCADE
                """
            )
        )
        db.commit()

        specialists = [
            {"name": f"Специалист {i}"}
            for i in range(1, cfg["specialists"] + 1)
        ]

        db.execute(insert(Specialist), specialists)

        services = [
            {
                "name": f"Услуга {i}",
                "duration_minutes": 30 if i % 2 else 60,
            }
            for i in range(1, cfg["services"] + 1)
        ]

        db.execute(insert(Service), services)
        db.commit()

        base_time = datetime(2026, 1, 1, 9, 0, 0)

        slots = []

        for i in range(cfg["slots"]):
            specialist_id = (i % cfg["specialists"]) + 1

            day = i // (cfg["specialists"] * 8)
            position = (i // cfg["specialists"]) % 8

            starts_at = (
                base_time
                + timedelta(days=day)
                + timedelta(minutes=60 * position)
            )

            slots.append(
                {
                    "specialist_id": specialist_id,
                    "starts_at": starts_at,
                    "duration_minutes": 60,
                    "is_available": True,
                }
            )

        for part in chunks(slots):
            db.execute(insert(Slot), part)

        db.commit()

        slot_ids = list(range(1, cfg["slots"] + 1))

        appointment_slot_ids = random.sample(
            slot_ids,
            cfg["appointments"],
        )

        appointments = []

        for i, slot_id in enumerate(appointment_slot_ids, start=1):
            status = "cancelled" if i % 10 == 0 else "active"

            service_id = random.randint(
                1,
                cfg["services"],
            )

            appointments.append(
                {
                    "slot_id": slot_id,
                    "service_id": service_id,
                    "client_name": f"Клиент {i}",
                    "status": status,
                    "created_at": (
                        datetime(2026, 1, 1)
                        + timedelta(minutes=i)
                    ),
                }
            )

        for part in chunks(appointments):
            db.execute(insert(Appointment), part)

        active_slot_ids = [
            appointment["slot_id"]
            for appointment in appointments
            if appointment["status"] == "active"
        ]

        for part in chunks(active_slot_ids):
            db.execute(
                text(
                    """
                    UPDATE slots
                    SET is_available = false
                    WHERE id = ANY(:ids)
                    """
                ),
                {"ids": part},
            )

        db.commit()

        print(f"profile={profile_name}")
        print(f"specialists={cfg['specialists']}")
        print(f"services={cfg['services']}")
        print(f"slots={cfg['slots']}")
        print(f"appointments={cfg['appointments']}")

    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "profile",
        choices=["small", "work"],
    )

    args = parser.parse_args()

    seed(args.profile)