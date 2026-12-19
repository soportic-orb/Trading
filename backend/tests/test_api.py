import pytest
from fastapi.testclient import TestClient

from inversio.api.app import create_app
from tests.fakes import buy

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(engine):  # type: ignore[no-untyped-def]
    with TestClient(create_app(engine, TOKEN)) as c:
        yield c


def test_short_token_rejected(engine) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        create_app(engine, "curt")


def test_auth_required(client) -> None:  # type: ignore[no-untyped-def]
    assert client.get("/health").status_code == 200
    assert client.get("/status").status_code == 401
    assert client.get("/status", headers={"Authorization": "Bearer dolent"}).status_code == 401
    assert client.get("/status", headers=H).status_code == 200


def test_status_portfolio_orders_decisions(client, engine, llm) -> None:  # type: ignore[no-untyped-def]
    client.put("/universe", headers=H, json={"assets": [{"symbol": "aapl", "asset_class": "stock"}]})
    llm.decision = buy()
    engine.run_cycle("stock")
    engine.snapshot()
    st = client.get("/status", headers=H).json()
    assert st["status"] == "running"
    pf = client.get("/portfolio", headers=H).json()
    assert pf["positions"][0]["symbol"] == "AAPL"
    assert pf["positions"][0]["stop_price"] == "95.0000"
    orders = client.get("/orders", headers=H).json()
    assert orders[0]["status"] == "filled"
    dec = client.get("/decisions", headers=H).json()
    assert dec[0]["analysts"]["technical"]["signal"] == "bullish"
    assert dec[0]["risk_approved"] is True
    one = client.get(f"/decisions/{dec[0]['id']}", headers=H).json()
    assert one["rationale"] == dec[0]["rationale"]
    assert client.get("/decisions/9999", headers=H).status_code == 404
    eq = client.get("/equity?days=7", headers=H).json()
    assert len(eq) >= 1


def test_pause_resume(client) -> None:  # type: ignore[no-untyped-def]
    assert client.post("/bot/pause", headers=H).json()["status"] == "paused"
    assert client.post("/bot/resume", headers=H).json()["status"] == "running"


def test_kill_requires_confirm(client) -> None:  # type: ignore[no-untyped-def]
    assert client.post("/bot/kill", headers=H, json={}).status_code == 400
    r = client.post("/bot/kill", headers=H, json={"confirm": True})
    assert r.status_code == 200 and r.json()["status"] == "killed"
    assert client.get("/status", headers=H).json()["status"] == "killed"


def test_risk_limits_tighten_and_loosen(client) -> None:  # type: ignore[no-untyped-def]
    cur = client.get("/risk-limits", headers=H).json()
    assert cur["max_position_pct"] == 10
    tighter = cur | {"max_position_pct": 5}
    r = client.put("/risk-limits", headers=H, json=tighter)
    assert r.status_code == 200 and r.json()["loosened"] == []
    looser = cur | {"max_position_pct": 15}
    r = client.put("/risk-limits", headers=H, json=looser)
    assert r.status_code == 409
    assert "max_position_pct" in r.json()["detail"]["loosened"]
    r = client.put("/risk-limits", headers=H, json=looser | {"confirm": True})
    assert r.status_code == 200
    assert client.get("/risk-limits", headers=H).json()["max_position_pct"] == 15


def test_risk_limits_validation(client) -> None:  # type: ignore[no-untyped-def]
    cur = client.get("/risk-limits", headers=H).json()
    assert client.put("/risk-limits", headers=H, json=cur | {"min_confidence": 2}).status_code == 422
    bad = cur | {"default_stop_loss_pct": 9, "max_stop_loss_pct": 8}
    assert client.put("/risk-limits", headers=H, json=bad).status_code == 422


def test_universe(client) -> None:  # type: ignore[no-untyped-def]
    body = {"assets": [{"symbol": "msft", "asset_class": "stock"}, {"symbol": "btc/eur", "asset_class": "crypto"}]}
    r = client.put("/universe", headers=H, json=body)
    assert r.status_code == 200
    assert {a["symbol"] for a in client.get("/universe", headers=H).json()} == {"MSFT", "BTC/EUR"}
    bad = {"assets": [{"symbol": "BTC", "asset_class": "crypto"}]}
    assert client.put("/universe", headers=H, json=bad).status_code == 422


def test_devices(client) -> None:  # type: ignore[no-untyped-def]
    body = {"token": "ExponentPushToken[abcdefghijk]", "platform": "ios"}
    r1 = client.post("/devices", headers=H, json=body)
    r2 = client.post("/devices", headers=H, json=body)
    assert r1.status_code == 201 and r1.json()["id"] == r2.json()["id"]


def test_tax_endpoint(client) -> None:  # type: ignore[no-untyped-def]
    r = client.get("/tax/2026", headers=H).json()
    assert r["year"] == 2026 and "disclaimer" in r
    assert client.get("/tax/1800", headers=H).status_code == 422


def test_manual_cycle(client, llm) -> None:  # type: ignore[no-untyped-def]
    client.put("/universe", headers=H, json={"assets": [{"symbol": "AAPL", "asset_class": "stock"}]})
    llm.decision = buy()
    r = client.post("/cycle/stock", headers=H)
    assert r.status_code == 202
    client.app.state.last_cycle.result(timeout=10)
    assert client.get("/orders", headers=H).json()[0]["symbol"] == "AAPL"
    assert client.post("/cycle/forex", headers=H).status_code == 422
