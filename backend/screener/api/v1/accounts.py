import re
import secrets
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field, field_validator
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from screener.core.auth import (
    HASHER,
    audit,
    digest,
    get_owned,
    rate,
    require,
    sign_in,
    verify_password,
)
from screener.db import models as m
from screener.db.session import now, one, owned, uid
from screener.dsl.models import Strict

router = APIRouter()
DUMMY_HASH = HASHER.hash(secrets.token_hex(32))


class Credentials(Strict):
    email: str = Field(max_length=254)
    password: str = Field(min_length=10, max_length=256)

    @field_validator("email")
    @classmethod
    def email_address(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Enter a valid email address.")
        return value


class Account(Strict):
    id: str
    email: str
    is_demo: bool
    is_admin: bool
    csrf_token: str | None


class TokenDraft(Strict):
    name: str = Field(min_length=1, max_length=80)
    scope: Literal["read", "read_write"] = "read"


def address(request: Request) -> str:
    return digest(request.client.host if request.client else "local")


@router.post("/auth/register", response_model=Account, status_code=201)
def register(body: Credentials, request: Request, response: Response) -> Any:
    rate(request, "register:" + address(request), 5, 3600)
    user = {
        "id": uid(),
        "email": body.email,
        "password_hash": HASHER.hash(body.password),
        "is_admin": False,
        "is_demo": False,
        "created_at": now(),
    }
    try:
        with request.app.state.db.app.begin() as conn:
            conn.execute(insert(m.users).values(**user))
            return sign_in(conn, request, response, user)
    except IntegrityError as exc:
        raise HTTPException(409, "Unable to create an account with those details.") from exc


@router.post("/auth/demo", response_model=Account, status_code=201)
def demo(request: Request, response: Response) -> Any:
    cfg = request.app.state.db.cfg
    if not cfg.demo_access or cfg.data_source != "fixture":
        raise HTTPException(404, "Demo workspace unavailable.")
    rate(request, "demo:" + address(request), 30, 3600)
    user = {
        "id": uid(),
        "email": "demo-" + uid() + "@example.invalid",
        "password_hash": DUMMY_HASH,
        "is_admin": False,
        "is_demo": True,
        "created_at": now(),
    }
    with request.app.state.db.app.begin() as conn:
        conn.execute(insert(m.users).values(**user))
        return sign_in(conn, request, response, user)


@router.post("/auth/login", response_model=Account)
def login(body: Credentials, request: Request, response: Response) -> Any:
    for key in [address(request), digest(body.email)]:
        rate(request, "login:" + key, 10, 900)
    with request.app.state.db.app.begin() as conn:
        user = one(conn, select(m.users).where(m.users.c.email == body.email))
        valid = verify_password(user["password_hash"] if user else DUMMY_HASH, body.password)
        if valid and user and not user["is_demo"]:
            return sign_in(conn, request, response, user)
        audit(conn, user["id"] if user else None, "login_failed")
    raise HTTPException(401, "Invalid email or password.")


@router.get("/auth/me", response_model=Account)
def me(request: Request) -> Any:
    a = require(request)
    return Account(
        id=a.id,
        email=a.email,
        is_admin=a.is_admin,
        is_demo=a.is_demo,
        csrf_token=a.csrf,
    )


@router.post("/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    a = require(request, session=True)
    with request.app.state.db.app.begin() as conn:
        conn.execute(
            delete(m.sessions).where(
                m.sessions.c.user_id == a.id,
                m.sessions.c.id == digest(request.cookies["sid"]),
            )
        )
    response = Response(status_code=204)
    response.delete_cookie("sid", path="/")
    return response


@router.delete("/auth/me", status_code=204)
def erase(request: Request) -> Response:
    a = require(request, session=True)
    with request.app.state.db.app.begin() as conn:
        conn.execute(delete(m.users).where(m.users.c.id == a.id))
    response = Response(status_code=204)
    response.delete_cookie("sid", path="/")
    return response


@router.get("/tokens")
def list_tokens(request: Request) -> list[dict[str, Any]]:
    a = require(request, session=True)
    with request.app.state.db.app.connect() as conn:
        return [
            {k: v for k, v in r.items() if k not in {"digest", "user_id"}}
            for r in conn.execute(owned(m.tokens, a.id)).mappings()
        ]


@router.post("/tokens", status_code=201)
def token(body: TokenDraft, request: Request) -> dict[str, str]:
    a = require(request, session=True)
    raw = "nls_pat_" + secrets.token_urlsafe(32)
    ident = uid()
    with request.app.state.db.app.begin() as conn:
        conn.execute(
            insert(m.tokens).values(
                id=ident,
                user_id=a.id,
                digest=digest(raw),
                created_at=now(),
                **body.model_dump(),
            )
        )
        audit(conn, a.id, "token_created")
    return {"id": ident, "token": raw}


@router.delete("/tokens/{item}", status_code=204)
def revoke(item: str, request: Request) -> Response:
    a = require(request, session=True)
    with request.app.state.db.app.begin() as conn:
        get_owned(conn, m.tokens, a.id, item)
        conn.execute(delete(m.tokens).where(m.tokens.c.id == item, m.tokens.c.user_id == a.id))
        audit(conn, a.id, "token_revoked")
    return Response(status_code=204)
