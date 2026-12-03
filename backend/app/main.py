"""FastAPI application entry point.

Run from the backend/ folder:  uvicorn app.main:app --reload --port 8000
"""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.ai.model_loader import startup_report
from app.core.config import get_settings
from app.core.hardening import (
    SecurityMiddleware,
    check_production,
    install_log_filter,
    reject_control_characters,
)
from app.routers import (
    admin_users,
    ai_status,
    auth,
    departments,
    doctor_verification,
    health,
    intakes,
    kiosks,
    patients,
    users,
    visits,
)

settings = get_settings()
check_production(settings)  # refuses to start with development placeholders in production
install_log_filter()  # access logs never contain query strings (search terms may be names)

_prod = not settings.is_development  # anything but an explicit APP_ENV=development


@asynccontextmanager
async def _lifespan(_: FastAPI):
    """Say at start-up which speech model and device will be used (shown in the server window)."""
    log = logging.getLogger("uvicorn.error")
    try:
        info, warnings = startup_report()
        for line in info:
            log.info(line)
        for line in warnings:
            log.warning(line)
    except Exception as exc:  # noqa: BLE001 - diagnostics must never stop the API
        log.warning("Speech diagnostics failed (%s)", type(exc).__name__)
    yield


app = FastAPI(
    lifespan=_lifespan,
    title=settings.app_name,
    version=settings.app_version,
    # Interactive API docs are for development only.
    docs_url=None if _prod else "/docs",
    redoc_url=None if _prod else "/redoc",
    openapi_url=None if _prod else "/openapi.json",
    dependencies=[Depends(reject_control_characters)],
)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """The usual 422. Text with broken Unicode cannot be echoed back, which used to end in a 500."""
    try:
        return await request_validation_exception_handler(request, exc)
    except UnicodeError:
        return JSONResponse(status_code=422, content={"detail": "The request contains characters that are not allowed."})


@app.exception_handler(OperationalError)
async def _database_unavailable(request: Request, exc: OperationalError):
    """The database cannot be reached: say so plainly, with the emergency number."""
    logging.getLogger("healthspeak").error("Database unavailable (%s)", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": (
        "The service is temporarily unavailable. Please try again. If this is serious, do not wait: go to the "
        f"emergency department or call {settings.emergency_number}.")})


# Security headers, no caching of API responses, early refusal of oversized bodies.
# (Added first so the CORS layer below wraps it: refusals still carry CORS headers.)
app.add_middleware(SecurityMiddleware, max_body_bytes=settings.audio_max_bytes + 1024 * 1024)

# Only the configured frontend origins may call the API from a browser.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Kiosk-Key"],
)

# Every route lives under /api so it never collides with frontend paths.
for r in (health.router, auth.router, users.router, admin_users.router, patients.router,
          intakes.router, ai_status.router, departments.router, visits.router,
          kiosks.router, doctor_verification.router):
    app.include_router(r, prefix="/api")
