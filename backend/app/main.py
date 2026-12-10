"""FastAPI application entry point: ``uvicorn app.main:app`` from the ``backend`` folder."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.config import get_settings, load_rule_config
from app.core.errors import AppError
from app.db import describe_database
from app.db.schema import DatabaseNotReadyError, assert_ready, inspect_database
from app.inventory.api import router as inventory_router
from app.maintenance import workflow as _maintenance_workflow  # noqa: F401  (registers the write endpoints)
from app.maintenance.api import router as maintenance_router
from app.maintenance.governance import router as governance_router
from app.maintenance.reports import router as reports_router
from app.maintenance.reports import site_router as site_reports_router
from app.rules.loader import load_ruleset

settings = get_settings()
logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

# Fail fast on a malformed rule configuration instead of at the first processing job.
_ruleset = load_ruleset(load_rule_config(settings.rule_config_path))
log.info(
    "Loaded rule configuration version %s: %d rules (%d executable)",
    _ruleset.version, len(_ruleset.rules), len(_ruleset.executable),
)

# Checks the database configuration only (a malformed URL stops start-up). Nothing is connected to or created here:
# the engine is opened on first use and the schema is managed by Alembic migrations.
log.info("Database: %s", describe_database())


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Refuse to serve on a database that is missing or at another migration revision. Read-only: the database is
    never created or migrated here, and there is no fallback to another database."""
    if settings.schema_check:
        try:
            report = assert_ready()
        except DatabaseNotReadyError as exc:
            log.critical("START-UP STOPPED. %s", exc)
            raise
        log.info("Database ready: revision %s (required %s)", report["revision"], report["required_revision"])
    yield


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version=settings.api_version,
    description="T-number and Site ID derivation service. Data is processed locally and kept in memory only.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Report-Reference"],
)


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.code, "message": exc.message, "details": exc.details})


@app.exception_handler(RequestValidationError)
async def request_validation_handler(_: Request, exc: RequestValidationError):
    details = [f"{'.'.join(str(p) for p in e.get('loc', [])[1:])}: {e.get('msg')}" for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": "invalid_request", "message": "The request is invalid.", "details": details})


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception):
    log.error("Unhandled error: %s", type(exc).__name__)
    log.debug("Unhandled error traceback", exc_info=exc)
    return JSONResponse(status_code=500, content={"error": "internal_error", "message": "An internal error occurred.", "details": []})


app.include_router(router)
app.include_router(inventory_router)
app.include_router(reports_router)  # before the maintenance router: its paths are more specific
app.include_router(site_reports_router)
app.include_router(maintenance_router)
app.include_router(governance_router)


@app.get("/api/diagnostics/database", include_in_schema=False)
def database_diagnostics(request: Request, full: bool = False):
    """Which database this backend uses and whether it matches the code. Local only: it names a file path, so it
    answers 404 unless diagnostics are switched on and the request comes from this machine."""
    local = request.client is not None and request.client.host in ("127.0.0.1", "::1", "testclient")
    if not (settings.local_diagnostics and local):
        raise HTTPException(status_code=404)
    return {"status": "ok", **inspect_database(full=full)}


@app.get("/", include_in_schema=False)
def root():
    return {"service": settings.app_name, "health": "/api/health", "api_docs": "/docs"}
