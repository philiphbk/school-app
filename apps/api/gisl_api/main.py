import logging
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from gisl_api import outbox
from gisl_api.database import database_url
from gisl_api.routes import attendance, auth, family, fees, marksheets, payments, promotion, results, school, setup


@asynccontextmanager
async def lifespan(_: FastAPI):
    outbox.start_worker()
    yield
    outbox.stop_worker()


app = FastAPI(title="GISL Schools API", version="0.6.0", docs_url=None, redoc_url=None, lifespan=lifespan)
logger = logging.getLogger(__name__)

for module in (auth, school, setup, marksheets, results, attendance, fees, payments, family, promotion):
    app.include_router(module.router, prefix="/v1")


NO_STORE = {"Cache-Control": "no-store"}


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Every error has a plain-language message; some add structured detail."""
    detail = exc.detail
    body = dict(detail) if isinstance(detail, dict) else {"message": str(detail)}
    return JSONResponse(body, status_code=exc.status_code, headers={**NO_STORE, **(exc.headers or {})})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [
        {"field": ".".join(str(p) for p in err["loc"][1:]), "message": err["msg"]}
        for err in exc.errors()
    ]
    return JSONResponse(
        {"message": "Some details need correcting.", "fields": fields},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        headers=NO_STORE,
    )


@app.middleware("http")
async def no_store(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


@cache
def expected_schema_revision() -> str | None:
    """The migration head this build expects the database to be at."""
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


@app.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def readiness(response: Response) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    url = database_url()
    if not url:
        logger.warning("Database readiness failed because DATABASE_URL is unset")
        return _unavailable(response)

    try:
        with psycopg.connect(url, connect_timeout=2, autocommit=True) as connection:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    except psycopg.errors.UndefinedTable:
        logger.warning("Database readiness failed because migrations have not run")
        return _unavailable(response)
    except psycopg.Error as error:
        logger.warning("Database readiness failed (%s)", type(error).__name__)
        return _unavailable(response)

    current = row[0] if row else None
    if current != expected_schema_revision():
        logger.warning(
            "Database readiness failed: schema revision %s, expected %s",
            current,
            expected_schema_revision(),
        )
        return _unavailable(response)

    return {"status": "ok"}


def _unavailable(response: Response) -> dict[str, str]:
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "unavailable"}
