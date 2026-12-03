"""Health endpoints.

/health       is the application usable? 503 when the database cannot be reached.
/health/live  is the process running? Never touches the database (for restart probes).
/health/db    the database check alone.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


def _database_up(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        # Log only the error type: the message can contain host/user details.
        logger.error("Database health check failed: %s", type(exc).__name__)
        return False


def _service_info() -> dict:
    settings = get_settings()
    return {"service": settings.app_name, "version": settings.app_version}


@router.get("")
def api_health(response: Response, db: Session = Depends(get_db)) -> dict:
    """200 only when the API can reach its database; otherwise 503 and status "degraded"."""
    up = _database_up(db)
    if not up:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if up else "degraded", "database": "connected" if up else "unavailable",
            **_service_info()}


@router.get("/live")
def liveness() -> dict:
    """The API process is running. Says nothing about the database."""
    return {"status": "ok", **_service_info()}


@router.get("/db")
def database_health(db: Session = Depends(get_db)) -> dict:
    """Runs SELECT 1 against PostgreSQL. Returns 503 if the database is unreachable."""
    if not _database_up(db):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable")
    return {"status": "ok", "database": "connected"}
