"""FastAPI application entry point.

Startup: logging → database tables → demo seed. Serves /api/* and, in
production, the built React frontend from ../frontend/dist.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config.config import BACKEND_DIR, settings
from config.database import Base, SessionLocal, engine, ensure_schema
from config.logger_config import setup_logging
from routers import (
    auth_router,
    candidate_router,
    custom_challenge_router,
    health_router,
    org_router,
    platform_router,
    super_admin_seed_router,
)
from services import seed_service
from services.errors import ServiceError

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    import db_operations.models  # noqa: F401 - registers tables on Base
    Base.metadata.create_all(bind=engine)
    ensure_schema()
    with SessionLocal() as db:
        seed_service.upgrade_and_seed(db)
    logger.info("%s started (env=%s)", settings.app.name, settings.app.environment)
    yield
    logger.info("%s stopped", settings.app.name)


app = FastAPI(
    title="CodePilot",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

for r in (
    health_router,
    auth_router,
    platform_router,
    org_router,
    candidate_router,
    super_admin_seed_router,
    custom_challenge_router,
):
    app.include_router(r.router, prefix="/api")


@app.exception_handler(ServiceError)
async def service_error_handler(_request: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, **({"errors": exc.details} if exc.details else {})})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(status_code=422, content={"detail": f"{loc}: {first.get('msg', 'invalid input')}" if loc else "Invalid input", "errors": exc.errors()})


@app.middleware("http")
async def access_log(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api"):
        logger.info("%s %s -> %s", request.method, request.url.path, response.status_code)
    return response


# ---- Frontend (production build) -------------------------------------------------
_dist = (BACKEND_DIR / settings.app.frontend_dist).resolve()
if _dist.is_dir():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        candidate = _dist / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_dist / "index.html")
else:
    logger.warning("Frontend build not found at %s; API only.", _dist)
