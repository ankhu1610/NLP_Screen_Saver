import hmac
import json
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import Field
from sqlalchemy import Connection, Table, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from screener.alerts.jobs import baseline, unsubscribe_token
from screener.api.v1.types import AlertRecord, Notification, SavedScreen
from screener.catalog import CATALOG
from screener.core.auth import audit, digest, get_owned, rate, require
from screener.db import models as m
from screener.db.session import now, one, owned, uid
from screener.dsl.models import Clause, Screen, Strict
from screener.dsl.validator import validate
from screener.engine.executor import Result, choices, execute

router = APIRouter()


class SaveDraft(Strict):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n]*\S[^\r\n]*$")
    description: str = Field(default="", max_length=500)
    source_text: str = Field(default="", max_length=500)
    screen: Screen


class Rename(Strict):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n]*\S[^\r\n]*$")


class AlertInput(Strict):
    kind: Literal["screen_change", "stock_condition", "screen_digest"]
    saved_screen_id: str | None = None
    symbol: str | None = None
    condition: Clause | None = None
    channels: list[Literal["in_app", "email"]] = Field(
        default=["in_app"], min_length=1, max_length=2
    )
    cooldown_days: int = Field(default=1, ge=1, le=365)


class Toggle(Strict):
    is_active: bool


def rows(request: Request, table: Table) -> list[dict[str, Any]]:
    a = require(request)
    with request.app.state.db.app.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(owned(table, a.id).order_by(table.c.created_at.desc())).mappings()
        ]


def create_once(
    request: Request,
    operation: str,
    body: Strict,
    create: Callable[[Connection, str], dict[str, Any]],
) -> dict[str, Any]:
    a = require(request, write=True)
    key = request.headers.get("Idempotency-Key")
    if key and len(key) > 128:
        raise HTTPException(422, "Idempotency key is too long.")
    fingerprint = digest(json.dumps(body.model_dump(), sort_keys=True))
    try:
        with request.app.state.db.app.begin() as conn:
            conn.execute(
                update(m.users).where(m.users.c.id == a.id).values(is_demo=m.users.c.is_demo)
            )
            if key:
                old = one(
                    conn,
                    owned(m.requests, a.id).where(
                        m.requests.c.key == key, m.requests.c.operation == operation
                    ),
                )
                if old:
                    if old["digest"] != fingerprint:
                        raise HTTPException(
                            409, "Idempotency key already used with different content."
                        )
                    return old["response"]
            result = create(conn, a.id)
            if key:
                conn.execute(
                    insert(m.requests).values(
                        user_id=a.id,
                        operation=operation,
                        key=key,
                        digest=fingerprint,
                        response=result,
                    )
                )
            audit(conn, a.id, operation)
            return result
    except IntegrityError as exc:
        raise HTTPException(409, "A screen with this name already exists.") from exc


@router.get("/saved-screens", response_model=list[SavedScreen])
def list_saved(request: Request) -> list[dict[str, Any]]:
    return rows(request, m.saved)


@router.post("/saved-screens", status_code=201, response_model=SavedScreen)
def save(body: SaveDraft, request: Request) -> dict[str, Any]:
    db = request.app.state.db
    normalized = validate(body.screen, choices(db)).screen

    def create(conn: Connection, user: str) -> dict[str, Any]:
        if len(conn.execute(owned(m.saved, user)).fetchmany(20)) >= 20:
            raise HTTPException(409, "The limit is 20 saved screens.")
        item = dict(
            body.model_dump(),
            id=uid(),
            user_id=user,
            name=body.name.strip(),
            screen=normalized.model_dump(),
            dsl_version=normalized.dsl_version,
            catalog_version=CATALOG.version,
            created_at=now(),
            updated_at=now(),
        )
        conn.execute(insert(m.saved).values(**item))
        return item

    return create_once(request, "save_screen", body, create)


@router.get("/saved-screens/{item}", response_model=SavedScreen)
def get_saved(item: str, request: Request) -> dict[str, Any]:
    a = require(request)
    with request.app.state.db.app.connect() as conn:
        return get_owned(conn, m.saved, a.id, item)


@router.patch("/saved-screens/{item}", response_model=SavedScreen)
def rename(item: str, body: Rename, request: Request) -> dict[str, Any]:
    a = require(request, write=True)
    try:
        with request.app.state.db.app.begin() as conn:
            row = get_owned(conn, m.saved, a.id, item)
            change = {"name": body.name.strip(), "updated_at": now()}
            conn.execute(
                update(m.saved)
                .where(m.saved.c.id == item, m.saved.c.user_id == a.id)
                .values(**change)
            )
            audit(conn, a.id, "rename_screen")
            return {**row, **change}
    except IntegrityError as exc:
        raise HTTPException(409, "A screen with this name already exists.") from exc


def remove(request: Request, table: Table, item: str) -> Response:
    a = require(request, write=True)
    with request.app.state.db.app.begin() as conn:
        get_owned(conn, table, a.id, item)
        conn.execute(delete(table).where(table.c.id == item, table.c.user_id == a.id))
        audit(conn, a.id, "delete_" + table.name)
    return Response(status_code=204)


@router.delete("/saved-screens/{item}", status_code=204)
def delete_saved(item: str, request: Request) -> Response:
    return remove(request, m.saved, item)


@router.post("/saved-screens/{item}/run", response_model=Result)
def run_saved(item: str, request: Request) -> Result:
    return execute(request.app.state.db, Screen.model_validate(get_saved(item, request)["screen"]))


@router.get("/alerts", response_model=list[AlertRecord])
def alerts(request: Request) -> list[dict[str, Any]]:
    return rows(request, m.alerts)


@router.post("/alerts", status_code=201, response_model=AlertRecord)
def make_alert(body: AlertInput, request: Request) -> dict[str, Any]:
    db = request.app.state.db

    def create(conn: Connection, user: str) -> dict[str, Any]:
        if (
            len(
                conn.execute(owned(m.alerts, user).where(m.alerts.c.is_active.is_(True))).fetchmany(
                    20
                )
            )
            >= 20
        ):
            raise HTTPException(409, "The limit is 20 active alerts.")
        record = dict(
            body.model_dump(),
            id=uid(),
            user_id=user,
            channels=sorted(set(body.channels) | {"in_app"}),
            is_active=True,
            last_state=None,
            last_fired_at=None,
            created_at=now(),
        )
        screen = None
        if body.kind == "stock_condition":
            if not body.symbol or not body.condition or body.saved_screen_id:
                raise HTTPException(422, "Choose a single stock and condition.")
            normalized = validate(Screen(clauses=[body.condition]), choices(db)).screen
            if len(normalized.clauses) != 1:
                raise HTTPException(422, "Use one explicit clause for a stock alert.")
            record["condition"] = normalized.clauses[0].model_dump()
        else:
            if not body.saved_screen_id or body.symbol or body.condition:
                raise HTTPException(422, "Choose a saved screen for this alert.")
            screen = Screen.model_validate(
                get_owned(conn, m.saved, user, body.saved_screen_id)["screen"]
            )
        baseline(db, conn, record, screen)
        conn.execute(insert(m.alerts).values(**record))
        return record

    return create_once(request, "create_alert", body, create)


@router.patch("/alerts/{item}")
def toggle(item: str, body: Toggle, request: Request) -> dict[str, Any]:
    a = require(request, write=True)
    with request.app.state.db.app.begin() as conn:
        conn.execute(update(m.users).where(m.users.c.id == a.id).values(is_demo=m.users.c.is_demo))
        old = get_owned(conn, m.alerts, a.id, item)
        if (
            body.is_active
            and not old["is_active"]
            and len(
                conn.execute(owned(m.alerts, a.id).where(m.alerts.c.is_active.is_(True))).fetchmany(
                    20
                )
            )
            >= 20
        ):
            raise HTTPException(409, "The limit is 20 active alerts.")
        conn.execute(
            update(m.alerts)
            .where(m.alerts.c.id == item, m.alerts.c.user_id == a.id)
            .values(is_active=body.is_active)
        )
        audit(conn, a.id, "toggle_alert")
        return {**old, "is_active": body.is_active}


@router.delete("/alerts/{item}", status_code=204)
def delete_alert(item: str, request: Request) -> Response:
    return remove(request, m.alerts, item)


@router.get("/alerts/{item}/events")
def events(item: str, request: Request) -> list[dict[str, Any]]:
    a = require(request)
    with request.app.state.db.app.connect() as conn:
        get_owned(conn, m.alerts, a.id, item)
        return [
            dict(r)
            for r in conn.execute(
                select(m.events)
                .where(m.events.c.alert_id == item)
                .order_by(m.events.c.data_as_of.desc())
            ).mappings()
        ]


@router.post("/alerts/{item}/test")
def test_alert(item: str, request: Request) -> dict[str, str]:
    a = require(request, write=True)
    rate(request, "alert-test:" + a.id, 5, 3600)
    with request.app.state.db.app.begin() as conn:
        get_owned(conn, m.alerts, a.id, item)
        identity = uid()
        conn.execute(
            insert(m.notifications).values(
                id=identity,
                user_id=a.id,
                title="Test notification",
                body="Your alert can receive in-app notifications.",
                created_at=now(),
            )
        )
    return {"id": identity}


@router.get("/notifications", response_model=list[Notification])
def notifications(request: Request, unread: bool = False) -> list[dict[str, Any]]:
    return [r for r in rows(request, m.notifications) if not unread or not r["read_at"]]


@router.post("/notifications/{item}/read")
def read_notification(item: str, request: Request) -> dict[str, bool]:
    a = require(request, write=True)
    with request.app.state.db.app.begin() as conn:
        get_owned(conn, m.notifications, a.id, item)
        conn.execute(
            update(m.notifications)
            .where(m.notifications.c.id == item, m.notifications.c.user_id == a.id)
            .values(read_at=now())
        )
    return {"read": True}


@router.get("/alerts/{item}/unsubscribe", response_class=HTMLResponse)
def unsubscribe_form(item: str, sig: str, request: Request) -> str:
    if not hmac.compare_digest(unsubscribe_token(request.app.state.db.cfg, item), sig):
        raise HTTPException(404, "Link not found.")
    return '<html lang="en"><title>Email preferences</title><form method="post"><button>Unsubscribe from this alert</button></form></html>'


@router.post("/alerts/{item}/unsubscribe")
def unsubscribe(item: str, sig: str, request: Request) -> dict[str, bool]:
    db = request.app.state.db
    if not hmac.compare_digest(unsubscribe_token(db.cfg, item), sig):
        raise HTTPException(404, "Link not found.")
    with db.app.begin() as conn:
        conn.execute(update(m.alerts).where(m.alerts.c.id == item).values(channels=["in_app"]))
    return {"unsubscribed": True}
