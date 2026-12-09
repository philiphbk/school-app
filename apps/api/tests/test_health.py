import os
import socket
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from gisl_api.main import app

API_ROOT = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
needs_database = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="Set TEST_DATABASE_URL to run database tests"
)

client = TestClient(app)


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _alembic(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL or ""},
        check=True,
    )


def test_liveness_needs_no_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_without_database_url_is_unavailable(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert response.headers["cache-control"] == "no-store"


def test_readiness_with_unreachable_database_is_unavailable(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL", f"postgresql://gisl:x@127.0.0.1:{_closed_port()}/gisl"
    )
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_readiness_response_hides_connection_details(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret-user:secret@127.0.0.1:1/x")
    response = client.get("/health/ready")
    assert "secret" not in response.text


@needs_database
def test_readiness_requires_migrated_schema(monkeypatch):
    _alembic("downgrade", "base")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        connection.execute("DROP TABLE IF EXISTS alembic_version")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)

    response = client.get("/health/ready")
    assert response.status_code == 503

    _alembic("upgrade", "head")
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@needs_database
def test_readiness_rejects_unexpected_schema_revision(monkeypatch):
    _alembic("upgrade", "head")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        (original,) = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        connection.execute("UPDATE alembic_version SET version_num = 'unknown'")
        try:
            assert client.get("/health/ready").status_code == 503
        finally:
            connection.execute("UPDATE alembic_version SET version_num = %s", (original,))
    assert client.get("/health/ready").status_code == 200
