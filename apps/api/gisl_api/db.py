from collections.abc import Iterator
from functools import cache

from fastapi import HTTPException, status
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from gisl_api.database import database_url, sqlalchemy_url


@cache
def _engine_for(url: str) -> Engine:
    return create_engine(sqlalchemy_url(url), pool_pre_ping=True, pool_size=5, max_overflow=5)


@cache
def _sessionmaker_for(url: str) -> sessionmaker[Session]:
    return sessionmaker(_engine_for(url), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One transaction per request: committed on success, rolled back on error.

    Always use Depends(get_db, scope="function"): the commit then happens
    before the response is sent, so a client that hears "saved" can read it
    straight back, and a failed commit is an error rather than a lost write.
    """
    url = database_url()
    if not url:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Service unavailable")
    session = _sessionmaker_for(url)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
