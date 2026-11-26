from screener.core.state import State
from screener.nlp.parser import redact


def test_fixed_window_enforces_quota(db) -> None:
    cache = State(db.cfg)
    assert all(cache.allow("sample", 4, 60) for _ in range(4))
    assert not cache.allow("sample", 4, 60)
    assert cache.allow("different-user", 4, 60)


def test_private_identifiers_redacted_and_html_is_served_with_headers(client) -> None:
    assert "example.invalid" not in redact("My email is example@example.invalid")
    res = client.get("/api/docs")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "object-src 'none'" in res.headers["content-security-policy"]
    assert res.headers["x-request-id"]


def test_streamed_request_obeys_the_same_size_limit(client) -> None:
    res = client.post("/api/v1/auth/demo", content=iter([b"x" * 32000, b"x" * 34000]))
    assert res.status_code == 413
    assert res.json()["request_id"] == res.headers["x-request-id"]
