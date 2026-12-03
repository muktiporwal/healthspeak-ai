"""Tests for the /api/health endpoints."""

from sqlalchemy.exc import OperationalError

from app.database.session import get_db
from app.main import app


def test_api_health_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] and body["database"] == "connected"


class _BrokenSession:
    def execute(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("password=secret host=db"))


def test_db_health_returns_503_without_leaking_details(client):
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = lambda: _BrokenSession()
    try:
        r = client.get("/api/health/db")
    finally:
        app.dependency_overrides[get_db] = previous
    assert r.status_code == 503
    assert r.json() == {"detail": "Database unavailable"}
    assert "secret" not in r.text


def test_overall_health_is_not_ok_when_the_database_is_down(client):
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = lambda: _BrokenSession()
    try:
        overall = client.get("/api/health")
        live = client.get("/api/health/live")
    finally:
        app.dependency_overrides[get_db] = previous
    assert overall.status_code == 503
    assert (overall.json()["status"], overall.json()["database"]) == ("degraded", "unavailable")
    assert "secret" not in overall.text
    assert live.status_code == 200 and live.json()["status"] == "ok"


def test_overall_health_against_a_closed_port(client):
    """A real connection failure, not a stand-in: nothing listens on this port."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none",
                           connect_args={"connect_timeout": 2})
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = lambda: Session(engine)
    try:
        r = client.get("/api/health")
    finally:
        app.dependency_overrides[get_db] = previous
        engine.dispose()
    assert r.status_code == 503 and r.json()["database"] == "unavailable"
    assert "nobody" not in r.text


def test_db_health_against_real_database(client):
    r = client.get("/api/health/db")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "connected"}
