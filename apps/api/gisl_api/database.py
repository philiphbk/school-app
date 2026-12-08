import os


def database_url() -> str | None:
    """Return DATABASE_URL as given, for psycopg."""
    return os.getenv("DATABASE_URL") or None


def sqlalchemy_url(url: str) -> str:
    """Select the psycopg 3 driver for SQLAlchemy and Alembic.

    Hosting providers issue plain postgres:// or postgresql:// URLs.
    """
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    raise ValueError("DATABASE_URL must be a PostgreSQL URL")
