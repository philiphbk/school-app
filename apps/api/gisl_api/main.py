import logging
from functools import cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Response, status
import psycopg

from gisl_api.database import database_url

app = FastAPI(title="GISL Schools API", version="0.1.0")
logger = logging.getLogger(__name__)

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
