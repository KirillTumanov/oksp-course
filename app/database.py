import os
import threading
import time

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://course:course@localhost:5432/kirill_tumanov",
)

engine = create_engine(DATABASE_URL)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


_profiler = threading.local()


def start_db_profile():
    _profiler.enabled = True
    _profiler.db_time = 0.0
    _profiler.query_count = 0


def stop_db_profile():
    _profiler.enabled = False
    return {
        "db_ms": getattr(_profiler, "db_time", 0.0) * 1000,
        "queries": getattr(_profiler, "query_count", 0),
    }


@event.listens_for(engine, "before_cursor_execute")
def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    if getattr(_profiler, "enabled", False):
        context._profile_started = time.perf_counter()
        _profiler.query_count += 1


@event.listens_for(engine, "after_cursor_execute")
def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    started = getattr(context, "_profile_started", None)
    if getattr(_profiler, "enabled", False) and started is not None:
        _profiler.db_time += time.perf_counter() - started


@event.listens_for(engine, "handle_error")
def handle_query_error(exception_context):
    context = exception_context.execution_context
    started = getattr(context, "_profile_started", None)
    if getattr(_profiler, "enabled", False) and started is not None:
        _profiler.db_time += time.perf_counter() - started


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
