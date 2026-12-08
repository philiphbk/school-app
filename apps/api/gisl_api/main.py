import logging
import os

from fastapi import FastAPI, Response, status
import psycopg

app = FastAPI(title="GISL Schools API", version="0.1.0")
logger = logging.getLogger(__name__)


@app.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def readiness(response: Response) -> dict[str, str]:
    database_url = os.getenv("DATABASE_URL")
    response.headers["Cache-Control"] = "no-store"
    if not database_url:
        logger.warning("Database readiness failed because DATABASE_URL is unset")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable"}

    try:
        with psycopg.connect(database_url, connect_timeout=2, autocommit=True) as connection:
            connection.execute("SELECT 1").fetchone()
    except psycopg.Error as error:
        logger.warning("Database readiness failed (%s)", type(error).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable"}

    return {"status": "ok"}
