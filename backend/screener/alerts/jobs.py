import hashlib
import hmac
import json
import smtplib
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from typing import Any

from sqlalchemy import Connection, delete, exists, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from screener.config import Settings
from screener.db import models as m
from screener.db.session import Database, now, one, owned, uid
from screener.dsl.models import Clause, Screen
from screener.dsl.validator import Invalid
from screener.engine.executor import all_symbols, explain_symbol


def last_day(db: Database) -> str | None:
    with db.ro.connect() as conn:
        return conn.scalar(select(func.max(m.snapshot.c.price_as_of)))


def condition_state(db: Database, record: dict[str, Any]) -> bool:
    cl = Clause.model_validate(record["condition"])
    return explain_symbol(db, Screen(clauses=[cl]), record["symbol"]).matched


def remember(conn: Connection, saved_id: str, day: str, symbols: list[str]) -> None:
    if conn.scalar(
        select(m.runs.c.id).where(m.runs.c.saved_screen_id == saved_id, m.runs.c.data_as_of == day)
    ):
        return
    try:
        with conn.begin_nested():
            conn.execute(
                insert(m.runs).values(
                    id=uid(),
                    saved_screen_id=saved_id,
                    data_as_of=day,
                    symbols=symbols,
                    result_hash=hashlib.sha256(json.dumps(sorted(symbols)).encode()).hexdigest(),
                    total=len(symbols),
                    ran_at=now(),
                )
            )
    except IntegrityError:
        pass


def baseline(db: Database, conn: Connection, alert: dict[str, Any], screen: Screen | None) -> None:
    day = last_day(db)
    if screen is not None and day:
        remember(conn, alert["saved_screen_id"], day, all_symbols(db, screen))
    if alert["kind"] == "stock_condition":
        alert["last_state"] = condition_state(db, alert)


def unsubscribe_token(cfg: Settings, alert_id: str) -> str:
    if not cfg.unsubscribe_secret:
        raise RuntimeError("Configure UNSUBSCRIBE_SECRET before enabling email.")
    return hmac.new(
        cfg.unsubscribe_secret.get_secret_value().encode(),
        alert_id.encode(),
        hashlib.sha256,
    ).hexdigest()


def deliver(db: Database, event_id: str) -> bool:
    claim = uid()
    with db.app.begin() as conn:
        locked = conn.execute(
            update(m.events)
            .where(m.events.c.id == event_id, m.events.c.status != "delivered")
            .values(status=m.events.c.status)
        )
        if not locked.rowcount:
            return False
        lease = one(conn, select(m.delivery_leases).where(m.delivery_leases.c.event_id == event_id))
        if lease and lease["expires_at"] > now():
            return False
        if lease:
            conn.execute(delete(m.delivery_leases).where(m.delivery_leases.c.event_id == event_id))
        conn.execute(
            insert(m.delivery_leases).values(
                event_id=event_id,
                token=claim,
                expires_at=(datetime.now(UTC) + timedelta(minutes=5)).isoformat(timespec="seconds"),
            )
        )
        conn.execute(update(m.events).where(m.events.c.id == event_id).values(status="sending"))
        event = one(conn, select(m.events).where(m.events.c.id == event_id))
        assert event
        alert = one(conn, select(m.alerts).where(m.alerts.c.id == event["alert_id"]))
        assert alert
        address = conn.scalar(select(m.users.c.email).where(m.users.c.id == alert["user_id"]))
        payload = event["payload"]
        names_for = (
            payload.get("entered", [])
            + payload.get("exited", [])
            + payload.get("symbols", [])
            + ([alert["symbol"]] if alert["symbol"] else [])
        )
        names = (
            conn.execute(
                select(m.snapshot.c.symbol, m.snapshot.c.name)
                .where(m.snapshot.c.symbol.in_(names_for[:40]))
                .order_by(m.snapshot.c.symbol)
            ).all()
            if names_for and "email" in alert["channels"]
            else []
        )
    cfg = db.cfg
    delivered = False
    if "email" not in alert["channels"]:
        delivered = True
    elif cfg.smtp_host and cfg.unsubscribe_secret and address:
        mail = EmailMessage()
        mail["To"], mail["From"], mail["Subject"] = (
            address,
            cfg.mail_from,
            " ".join(event["payload"]["title"].splitlines())[:180],
        )
        mail["Message-ID"] = "<" + event_id + "@nl-screener.local>"
        link = (
            cfg.public_base_url.rstrip("/")
            + "/api/v1/alerts/"
            + alert["id"]
            + "/unsubscribe?sig="
            + unsubscribe_token(cfg, alert["id"])
        )
        mail.set_content(
            event["payload"]["body"]
            + "".join(f"\n{symbol} · {name}" for symbol, name in names)
            + "\nData as of "
            + event["data_as_of"]
            + "\n"
            + cfg.public_base_url
            + "/alerts\nUnsubscribe: "
            + link
            + "\nInformation only, not investment advice."
        )
        for attempt in range(3):
            try:
                with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=5) as smtp:
                    if cfg.smtp_starttls:
                        smtp.starttls()
                    if cfg.smtp_user and cfg.smtp_password:
                        smtp.login(cfg.smtp_user, cfg.smtp_password.get_secret_value())
                    smtp.send_message(mail)
                delivered = True
                break
            except (OSError, smtplib.SMTPException):
                if attempt < 2:
                    time.sleep(0.25 * 2**attempt)
    with db.app.begin() as conn:
        finished = conn.execute(
            update(m.events)
            .where(
                m.events.c.id == event_id,
                exists(
                    select(m.delivery_leases.c.event_id).where(
                        m.delivery_leases.c.event_id == event_id, m.delivery_leases.c.token == claim
                    )
                ),
            )
            .values(
                status="delivered" if delivered else "failed",
                delivered_at=now() if delivered else None,
            )
        )
        if not finished.rowcount:
            return False
        conn.execute(
            delete(m.delivery_leases).where(
                m.delivery_leases.c.event_id == event_id, m.delivery_leases.c.token == claim
            )
        )
    return delivered


def record_event(
    conn: Connection, alert: dict[str, Any], day: str, payload: dict[str, Any]
) -> str | None:
    event_id = uid()
    try:
        with conn.begin_nested():
            conn.execute(
                insert(m.events).values(
                    id=event_id,
                    alert_id=alert["id"],
                    data_as_of=day,
                    payload=payload,
                    status="pending",
                )
            )
    except IntegrityError:
        return None
    conn.execute(
        insert(m.notifications).values(
            id=uid(),
            user_id=alert["user_id"],
            alert_event_id=event_id,
            title=payload["title"],
            body=payload["body"],
            created_at=now(),
        )
    )
    return event_id


def active_ids(db: Database) -> Iterator[str]:
    cursor = ""
    while True:
        with db.app.connect() as conn:
            batch = list(
                conn.scalars(
                    select(m.alerts.c.id)
                    .where(m.alerts.c.is_active.is_(True), m.alerts.c.id > cursor)
                    .order_by(m.alerts.c.id)
                    .limit(200)
                )
            )
        if not batch:
            return
        yield from batch
        cursor = batch[-1]


def evaluate(db: Database) -> int:
    day = last_day(db)
    if not day:
        return 0
    created = 0
    for item in active_ids(db):
        with db.app.begin() as conn:
            # Take a write lock before reading the previous state, including in SQLite local mode.
            lock = conn.execute(
                update(m.alerts)
                .where(m.alerts.c.id == item, m.alerts.c.is_active.is_(True))
                .values(is_active=True)
            )
            if not lock.rowcount:
                continue
            alert = one(conn, select(m.alerts).where(m.alerts.c.id == item))
            assert alert
            payload = None
            try:
                if alert["kind"] == "stock_condition":
                    current = condition_state(db, alert)
                    permitted = not alert["last_fired_at"] or date.fromisoformat(
                        day
                    ) >= date.fromisoformat(alert["last_fired_at"]) + timedelta(
                        days=alert["cooldown_days"]
                    )
                    if current and alert["last_state"] is False and permitted:
                        payload = {
                            "title": alert["symbol"] + " meets your condition",
                            "body": alert["condition"]["label"],
                        }
                    conn.execute(
                        update(m.alerts).where(m.alerts.c.id == item).values(last_state=current)
                    )
                else:
                    saved = one(
                        conn,
                        owned(m.saved, alert["user_id"]).where(
                            m.saved.c.id == alert["saved_screen_id"]
                        ),
                    )
                    if not saved:
                        continue
                    symbols = all_symbols(db, Screen.model_validate(saved["screen"]))
                    previous = one(
                        conn,
                        select(m.runs)
                        .where(
                            m.runs.c.saved_screen_id == saved["id"],
                            m.runs.c.data_as_of < day,
                        )
                        .order_by(m.runs.c.data_as_of.desc())
                        .limit(1),
                    )
                    remember(conn, saved["id"], day, symbols)
                    if alert["kind"] == "screen_digest" and date.fromisoformat(day).weekday() == 0:
                        payload = {
                            "title": saved["name"] + " weekly digest",
                            "body": ", ".join(symbols) or "No matches.",
                            "symbols": symbols,
                        }
                    elif alert["kind"] == "screen_change" and previous:
                        entered = sorted(set(symbols) - set(previous["symbols"]))
                        exited = sorted(set(previous["symbols"]) - set(symbols))
                        if entered or exited:
                            payload = {
                                "title": saved["name"] + " changed",
                                "entered": entered[:20],
                                "exited": exited[:20],
                                "body": "Entered: "
                                + (", ".join(entered[:20]) or "none")
                                + ". Left: "
                                + (", ".join(exited[:20]) or "none")
                                + ".",
                            }
            except (Invalid, ValueError):
                conn.execute(update(m.alerts).where(m.alerts.c.id == item).values(is_active=False))
                payload = {
                    "title": "Screen needs an update",
                    "body": "Open the saved screen and update its filters.",
                }
            if payload and record_event(conn, alert, day, payload):
                created += 1
                conn.execute(
                    update(m.alerts).where(m.alerts.c.id == item).values(last_fired_at=day)
                )
    with db.app.connect() as conn:
        pending = list(
            conn.scalars(
                select(m.events.c.id).where(m.events.c.status.in_(["pending", "failed", "sending"]))
            )
        )
    for event_id in pending:
        deliver(db, event_id)
    return created
