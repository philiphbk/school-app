import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

API_ROOT = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


def migrate(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=API_ROOT,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL or ""},
        check=True,
        capture_output=True,
    )


@pytest.fixture
def database(monkeypatch):
    """A migrated, empty test database for one test."""
    if not TEST_DATABASE_URL:
        pytest.skip("Set TEST_DATABASE_URL to run database tests")
    migrate("upgrade", "head")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
            )
        ]
        if tables:
            conn.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("GISL_COOKIE_SECURE", "false")
    return TEST_DATABASE_URL


class Browser:
    """A signed-in browser: keeps cookies and sends the CSRF header."""

    def __init__(self, app):
        self.client = TestClient(app)

    def _headers(self):
        token = self.client.cookies.get("gisl_csrf")
        return {"X-CSRF-Token": token} if token else {}

    def get(self, path, **kw):
        return self.client.get("/v1" + path, **kw)

    def post(self, path, json=None, **kw):
        return self.client.post("/v1" + path, json=json, headers=self._headers(), **kw)

    def put(self, path, json=None, **kw):
        return self.client.put("/v1" + path, json=json, headers=self._headers(), **kw)

    def delete(self, path, **kw):
        return self.client.delete("/v1" + path, headers=self._headers(), **kw)

    def ok(self, method, path, json=None, status=(200, 201)):
        response = getattr(self, method)(path, json=json) if method != "get" else self.get(path)
        assert response.status_code in (status if isinstance(status, tuple) else (status,)), response.text
        return response.json()


from tests.journey import school  # noqa: E402,F401  (shared fixture)
