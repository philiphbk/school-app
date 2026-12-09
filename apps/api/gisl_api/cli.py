"""Operator commands.

  uv run python -m gisl_api.cli create-school --name "GISL Schools" --slug gisl \
      --admin-email head@example.com --admin-name "Head Teacher"
      Prints a one-time invitation link path for the first administrator.

  uv run python -m gisl_api.cli seed-demo --password "a demo passphrase"
      Creates a demo school with synthetic pupils and marks. Development only.
"""
from __future__ import annotations

import argparse
import secrets
import sys

from sqlalchemy import select

from gisl_api.common import current_policy_row, normalize_email
from gisl_api.db import get_db
from gisl_api.models import Invitation, School, User
from gisl_api.routes.auth import INVITATION_LIFETIME
from gisl_api.security import now, token_hash


class SchoolExists(Exception):
    pass


def create_school(name: str, slug: str, admin_email: str, admin_name: str) -> str:
    """Create a school with its default policy; return the admin invitation token."""
    session_iter = get_db()
    db = next(session_iter)
    try:
        if db.scalar(select(School.id).where(School.slug == slug)):
            raise SchoolExists(slug)
        school = School(name=name, slug=slug)
        db.add(school)
        db.flush()
        current_policy_row(db, school.id)
        email = normalize_email(admin_email)
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            # The invitation needs a creator; the first one records the invitee.
            user = User(email=email, full_name=admin_name, password_hash=None)
            db.add(user)
            db.flush()
        token = secrets.token_urlsafe(32)
        db.add(
            Invitation(
                school_id=school.id,
                email=email,
                full_name=admin_name,
                role="admin",
                token_hash=token_hash(token),
                created_by=user.id,
                expires_at=now() + INVITATION_LIFETIME,
            )
        )
        db.flush()
    except BaseException:
        session_iter.throw(*sys.exc_info())
        raise
    next(session_iter, None)
    return token


def _create_school_command(args: argparse.Namespace) -> int:
    try:
        token = create_school(args.name, args.slug, args.admin_email, args.admin_name)
    except SchoolExists:
        print(f"A school with slug {args.slug!r} already exists.", file=sys.stderr)
        return 1
    print(f"Created {args.name} ({args.slug}).")
    print(f"Send the administrator this link (valid 14 days): /invite/{token}")
    return 0


def _seed_demo_command(args: argparse.Namespace) -> int:
    from gisl_api.demo import seed

    if len(args.password) < 10:
        print("Use a password of at least 10 characters.", file=sys.stderr)
        return 1
    seed(args.password)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gisl_api.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    school = commands.add_parser("create-school", help="Create a school and invite its first administrator")
    school.add_argument("--name", required=True)
    school.add_argument("--slug", required=True)
    school.add_argument("--admin-email", required=True)
    school.add_argument("--admin-name", required=True)
    school.set_defaults(func=_create_school_command)
    demo = commands.add_parser("seed-demo", help="Create a demo school with synthetic pupils and marks")
    demo.add_argument("--password", required=True, help="Password for every demo account (10+ characters)")
    demo.set_defaults(func=_seed_demo_command)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
