import json

from fastapi.testclient import TestClient

from screener.main import create_app

BASE = "/api/v1"


def events(response):
    return [
        (chunk.splitlines()[0][7:], json.loads(chunk.splitlines()[1][6:]))
        for chunk in response.text.strip().split("\n\n")
    ]


def test_public_contract_and_authentication(client) -> None:
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").json()["data_as_of"] == "2026-11-20"
    assert (
        len(client.get(BASE + "/metrics").json()) == 53
        and len(client.get(BASE + "/concepts").json()) == 24
    )
    resp = client.get(BASE + "/openapi.json")
    assert resp.status_code == 200 and "x-request-id" in resp.headers
    for path in [
        "/auth/me",
        "/tokens",
        "/conversations",
        "/saved-screens",
        "/alerts",
        "/notifications",
        "/stocks",
        "/data/status",
    ]:
        assert client.get(BASE + path).status_code == 401
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/docs-assets/swagger-ui.css").status_code == 200


def test_public_demo_keeps_operating_metrics_private_and_the_catalog_public(db) -> None:
    config = db.cfg.model_copy(update={"expose_internal_metrics": False})
    with TestClient(create_app(config)) as client:
        assert client.get("/internal/metrics").status_code == 404
        assert client.get(BASE + "/metrics").status_code == 200
        assert client.post(BASE + "/screens/run", json={"screen": {}}).status_code == 401


def test_chat_refinement_undo_why_not_and_confirmations(signed) -> None:
    row = signed.post(BASE + "/conversations", json={}).json()
    url = BASE + "/conversations/" + row["id"]

    def send(text):
        result = dict(events(signed.post(url + "/messages", json={"message": text})))
        assert "done" in result, result
        return result

    first = send("Find profitable companies with low debt and increasing revenue")
    assert first["results"]["total"] == 6
    refined = send("Only Information Technology")
    assert refined["results"]["total"] == 3
    undone = signed.post(
        url + "/patch", json={"undo": True, "revision": refined["done"]["conversation"]["revision"]}
    )
    assert undone.json()["results"]["total"] == 6
    assert signed.post(url + "/patch", json={"undo": True, "revision": 0}).status_code == 409
    miss = send("Why isn't FX07 here?")
    assert not miss["explanation"]["matched"]
    ask = send("Save this as Quality Compounders and alert me when a new stock qualifies")
    assert ask["confirm"]["payload"]["alert"]["kind"] == "screen_change"
    assert (
        signed.get(BASE + "/saved-screens").json() == []
        and signed.get(BASE + "/alerts").json() == []
    )
    assert "results" not in send("Should I buy FX01?")
    assert signed.post(url + "/messages", json={"message": "a" * 501}).status_code == 422


def test_stock_data_health_and_admin_access(signed) -> None:
    assert len(signed.get(BASE + "/stocks?q=Aster").json()) == 1
    assert signed.get(BASE + "/stocks/FX01").json()["symbol"] == "FX01"
    assert len(signed.get(BASE + "/stocks/FX01/prices?range=1y").json()) == 252
    assert len(signed.get(BASE + "/stocks/FX01/financials").json()) == 5
    assert signed.get(BASE + "/stocks/UNKNOWN").status_code == 404
    assert signed.get(BASE + "/data/status").json()["universe_size"] == 40
    assert signed.post(BASE + "/admin/etl/publish").status_code == 403
    invalid = signed.post(
        BASE + "/screens/run",
        json={"screen": {"sort": [{"metric": "unknown", "direction": "asc"}]}},
    )
    assert invalid.status_code == 422 and invalid.json()["errors"][0]["code"] == "UNKNOWN_METRIC"
    assert (
        signed.post(BASE + "/screens/parse", json={"message": "define ROCE"}).json()["term"]
        == "roce"
    )
