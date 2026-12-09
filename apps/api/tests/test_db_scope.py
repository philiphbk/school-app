"""Every route commits before its response is sent."""
from fastapi.routing import APIRoute

from gisl_api.db import get_db
from gisl_api.routes import attendance, auth, family, fees, marksheets, payments, promotion, results, school, setup

MODULES = (auth, school, setup, marksheets, results, attendance, fees, payments, family, promotion)


def _db_scopes(dependant, found):
    for sub in dependant.dependencies:
        if sub.call is get_db:
            found.append(sub.scope)
        _db_scopes(sub, found)
    return found


def test_database_session_closes_before_the_response():
    checked = 0
    for route in (r for m in MODULES for r in m.router.routes):
        if isinstance(route, APIRoute):
            scopes = _db_scopes(route.dependant, [])
            assert all(s == "function" for s in scopes), f"{route.path} commits after responding: use scope='function'"
            checked += bool(scopes)
    assert checked > 50
