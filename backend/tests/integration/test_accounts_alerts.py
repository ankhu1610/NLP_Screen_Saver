import secrets
from unittest.mock import patch

from sqlalchemy import func, insert, select, update

from screener.alerts.jobs import deliver, evaluate
from screener.config import Settings
from screener.data.etl.snapshot import publish
from screener.data.providers.fixture import fixture
from screener.db import models as m
from screener.db.session import Database

BASE = "/api/v1"


def test_an_active_delivery_claim_is_respected_and_an_expired_claim_recovers(
    signed, db, r4
) -> None:
    saved = signed.post(
        BASE + "/saved-screens", json={"name": "Membership", "screen": r4.model_dump()}
    ).json()
    signed.post(
        BASE + "/alerts",
        json={"kind": "screen_change", "saved_screen_id": saved["id"], "channels": ["in_app"]},
    ).raise_for_status()
    publish(db, *fixture(2), "fixture")
    assert evaluate(db) == 1
    with db.app.begin() as conn:
        event_id = conn.scalar(select(m.events.c.id))
        conn.execute(update(m.events).where(m.events.c.id == event_id).values(status="sending"))
        conn.execute(
            insert(m.delivery_leases).values(
                event_id=event_id, token="other-worker", expires_at="2999-01-01T00:00:00+00:00"
            )
        )
    assert not deliver(db, event_id)
    with db.app.begin() as conn:
        conn.execute(
            update(m.delivery_leases)
            .where(m.delivery_leases.c.event_id == event_id)
            .values(expires_at="2000-01-01T00:00:00+00:00")
        )
    assert deliver(db, event_id)
    assert not deliver(db, event_id)


def test_g05_adds_only_fx07_and_delivers_exactly_once(signed, db, r4) -> None:
    saved = signed.post(
        BASE + "/saved-screens", json={"name": "Quality", "screen": r4.model_dump()}
    ).json()
    alert = signed.post(
        BASE + "/alerts",
        json={
            "kind": "screen_change",
            "saved_screen_id": saved["id"],
            "channels": ["in_app", "email"],
        },
    )
    assert alert.status_code == 201
    day, b = fixture(2)
    publish(db, day, b, "fixture")
    cfg = db.cfg.model_copy(update={"smtp_host": "localhost"})
    cfg = Settings.model_validate(
        {**cfg.model_dump(), "unsubscribe_secret": secrets.token_urlsafe(32)}
    )
    maildb = Database(cfg)
    try:
        with patch("screener.alerts.jobs.smtplib.SMTP") as smtp:
            assert evaluate(maildb) == 1
            assert evaluate(maildb) == 0
            sent = smtp.return_value.__enter__.return_value.send_message
            assert sent.call_count == 1
            assert (
                "FX07" in sent.call_args.args[0].get_content()
                and "Unsubscribe" in sent.call_args.args[0].get_content()
            )
        ev = signed.get(BASE + "/alerts/" + alert.json()["id"] + "/events").json()
        assert (
            len(ev) == 1
            and ev[0]["payload"]["entered"] == ["FX07"]
            and ev[0]["status"] == "delivered"
        )
        assert len(signed.get(BASE + "/notifications?unread=1").json()) == 1
    finally:
        maildb.close()


def test_ownership_csrf_scopes_and_idempotency(signed, db, r4) -> None:
    body = {"name": "Private screen", "screen": r4.model_dump()}
    assert signed.get(BASE + "/auth/me").status_code == 200
    first = signed.post(
        BASE + "/saved-screens", json=body, headers={"Idempotency-Key": "same-request"}
    )
    again = signed.post(
        BASE + "/saved-screens", json=body, headers={"Idempotency-Key": "same-request"}
    )
    assert (
        first.json()["id"] == again.json()["id"]
        and len(signed.get(BASE + "/saved-screens").json()) == 1
    )
    assert (
        signed.post(
            BASE + "/saved-screens",
            json={**body, "name": "Different"},
            headers={"Idempotency-Key": "same-request"},
        ).status_code
        == 409
    )
    assert (
        signed.post(
            BASE + "/conversations", json={}, headers={"X-CSRF-Token": "invalid"}
        ).status_code
        == 403
    )
    raw = signed.post(BASE + "/tokens", json={"name": "Notebook", "scope": "read"}).json()["token"]
    headers = {"Authorization": "Bearer " + raw}
    assert (
        signed.post(
            BASE + "/screens/run", json={"screen": r4.model_dump()}, headers=headers
        ).status_code
        == 200
    )
    assert signed.post(BASE + "/saved-screens", json=body, headers=headers).status_code == 403
    with db.app.connect() as conn:
        assert raw not in str(conn.execute(select(m.tokens)).all())
        assert signed.cookies.get("sid") not in str(conn.execute(select(m.sessions)).all())
    new = signed.post(BASE + "/auth/demo").json()
    signed.headers["X-CSRF-Token"] = new["csrf_token"]
    for method, url in [("GET", ""), ("PATCH", ""), ("DELETE", ""), ("POST", "/run")]:
        assert (
            signed.request(
                method,
                BASE + "/saved-screens/" + first.json()["id"] + url,
                json={"name": "Foreign"} if method == "PATCH" else None,
            ).status_code
            == 404
        )
    assert signed.get(BASE + "/saved-screens").json() == []


def test_register_login_revoke_and_delete_own_data(client, db) -> None:
    user = {"email": "analyst@example.invalid", "password": "a local example passphrase"}
    a = client.post(BASE + "/auth/register", json=user)
    assert a.status_code == 201 and "httponly" in a.headers["set-cookie"].lower()
    client.headers["X-CSRF-Token"] = a.json()["csrf_token"]
    assert client.post(BASE + "/auth/logout").status_code == 204
    assert client.get(BASE + "/auth/me").status_code == 401
    login = client.post(BASE + "/auth/login", json=user)
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    token = client.post(BASE + "/tokens", json={"name": "Personal", "scope": "read_write"}).json()
    assert client.delete(BASE + "/tokens/" + token["id"]).status_code == 204
    assert (
        client.get(
            BASE + "/auth/me", headers={"Authorization": "Bearer " + token["token"]}
        ).status_code
        == 401
    )
    client.post(BASE + "/conversations", json={})
    assert client.delete(BASE + "/auth/me").status_code == 204
    with db.app.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(m.conversations)) == 0
