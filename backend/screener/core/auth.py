import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request, Response
from sqlalchemy import Connection, Table, delete, insert, select, update

from screener.db import models as m
from screener.db.session import Database, now, one, owned, uid

HASHER = PasswordHasher()


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def audit(conn: Connection, user_id: str | None, action: str) -> None:
    conn.execute(
        insert(m.audits).values(id=uid(), user_id=user_id, action=action, created_at=now())
    )


def rate(request: Request, key: str, n: int, seconds: int) -> None:
    if not request.app.state.cache.allow(key, n, seconds):
        raise HTTPException(429, "Rate limit reached.", headers={"Retry-After": str(seconds)})


@dataclass
class Actor:
    id: str
    email: str
    is_admin: bool
    is_demo: bool
    csrf: str | None
    token_scope: str | None


def require(request: Request, *, write: bool = False, session: bool = False) -> Actor:
    db: Database = request.app.state.db
    bearer = request.headers.get("authorization", "")
    sid = request.cookies.get("sid", "")
    with db.app.begin() as conn:
        csrf = None
        scope = None
        if bearer.startswith("Bearer nls_pat_") and not session:
            rec = one(conn, select(m.tokens).where(m.tokens.c.digest == digest(bearer[7:])))
            if not rec:
                raise HTTPException(401, "Sign in to continue.")
            scope = rec["scope"]
            if write and scope != "read_write":
                raise HTTPException(403, "This token has read-only access.")
        else:
            rec = (
                one(conn, select(m.sessions).where(m.sessions.c.id == digest(sid)))
                if sid and not bearer
                else None
            )
            if not rec:
                raise HTTPException(401, "Sign in to continue.")
            current = datetime.now(UTC)
            if current - datetime.fromisoformat(rec["last_seen"]) > timedelta(
                days=7
            ) or current - datetime.fromisoformat(rec["created_at"]) > timedelta(days=30):
                raise HTTPException(401, "Session expired.")
            csrf = rec["csrf"]
            if request.method not in {
                "GET",
                "HEAD",
                "OPTIONS",
            } and not secrets.compare_digest(csrf, request.headers.get("X-CSRF-Token", "")):
                raise HTTPException(403, "Refresh your session to continue.")
            if current - datetime.fromisoformat(rec["last_seen"]) > timedelta(minutes=1):
                conn.execute(
                    update(m.sessions).where(m.sessions.c.id == rec["id"]).values(last_seen=now())
                )
        user = one(conn, select(m.users).where(m.users.c.id == rec["user_id"]))
        if not user:
            raise HTTPException(401, "Sign in to continue.")
        request.state.actor_hash = digest(user["id"])
        return Actor(user["id"], user["email"], user["is_admin"], user["is_demo"], csrf, scope)


def sign_in(
    conn: Connection, request: Request, response: Response, user: dict[str, Any]
) -> dict[str, Any]:
    sid = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    previous = request.cookies.get("sid")
    if previous:
        conn.execute(delete(m.sessions).where(m.sessions.c.id == digest(previous)))
    conn.execute(
        insert(m.sessions).values(
            id=digest(sid),
            user_id=user["id"],
            csrf=csrf,
            created_at=now(),
            last_seen=now(),
        )
    )
    response.set_cookie(
        "sid",
        sid,
        max_age=30 * 86400,
        httponly=True,
        secure=request.app.state.db.cfg.session_secure,
        samesite="lax",
        path="/",
    )
    audit(conn, user["id"], "login")
    return {
        "id": user["id"],
        "email": user["email"],
        "is_demo": user["is_demo"],
        "is_admin": user["is_admin"],
        "csrf_token": csrf,
    }


def verify_password(encoded: str, password: str) -> bool:
    try:
        return HASHER.verify(encoded, password)
    except VerifyMismatchError:
        return False


def get_owned(conn: Connection, table: Table, user: str, item: str) -> dict[str, Any]:
    row = one(conn, owned(table, user).where(table.c.id == item))
    if row is None:
        raise HTTPException(404, "Item not found.")
    return row
