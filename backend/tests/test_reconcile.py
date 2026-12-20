"""Conciliació diària de la cartera interna amb el compte real del broker."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select

from inversio.agents.pipeline import AgentPipeline
from inversio.api.app import create_app
from inversio.brokers.base import BrokerAccount
from inversio.engine import Engine, EngineConfig
from inversio.models import BotState, Position, Reconciliation, UniverseAsset
from inversio.reconcile import reconcile
from tests.fakes import FakeLiveBroker, FakeLLM, buy

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


def setup(sf, market, notifier, clock):  # type: ignore[no-untyped-def]
    """Motor live amb una posició d'AAPL comprada pel bot."""
    broker = FakeLiveBroker("ibkr-live", market, clock)
    e = Engine(sf, market, {"stock": broker}, AgentPipeline(FakeLLM(buy(size=10)), parallel=False), notifier,
               EngineConfig(stock_starting_cash_eur=Decimal("1000"), mode="live"), clock=clock)
    e.initialize()
    with sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"
    e.run_cycle("stock")
    with sf() as s:
        pos = s.scalars(select(Position)).one()
        cash = e.status_summary()["cash_eur"]
    # Compte real coherent amb el llibre intern (en USD, 0,9 € per $).
    broker.account = BrokerAccount(cash={"USD": Decimal(cash) / Decimal("0.9")}, positions={"AAPL": pos.qty})
    return e, broker, pos.qty


def status(e: Engine) -> str:
    with e.sf() as s:
        return s.get(BotState, 1).status


def test_ok_when_books_match(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, _, _ = setup(sf, market, notifier, clock)
    [rec] = reconcile(e)
    assert rec.status == "ok" and rec.issues == []
    assert status(e) == "running"


def test_extra_holdings_are_only_a_warning(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, broker, qty = setup(sf, market, notifier, clock)
    broker.account.positions = {"AAPL": qty + 5, "TSLA": Decimal(3)}
    broker.account.cash["EUR"] = Decimal("5000")  # diners de l'usuari
    [rec] = reconcile(e)
    assert rec.status == "warning"
    assert [i["kind"] for i in rec.issues] == ["position_extra"]
    assert status(e) == "running"


def test_missing_position_pauses_bot(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, broker, qty = setup(sf, market, notifier, clock)
    broker.account.positions = {"AAPL": qty - 1}
    [rec] = reconcile(e)
    assert rec.status == "mismatch"
    assert rec.issues[0]["kind"] == "position_missing"
    assert status(e) == "paused"
    assert any("Discrepància" in t for t, _, _ in notifier.sent)


def test_cash_short_and_negative_balance(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, broker, _ = setup(sf, market, notifier, clock)
    broker.account.cash = {"USD": Decimal("-10"), "EUR": Decimal("50")}
    [rec] = reconcile(e)
    kinds = {i["kind"] for i in rec.issues}
    assert rec.status == "mismatch" and kinds == {"negative_cash", "cash_short"}
    assert status(e) == "paused"


def test_crypto_matched_by_base_asset_with_fee_tolerance(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    broker = FakeLiveBroker("kraken", market, clock)
    e = Engine(sf, market, {"crypto": broker}, AgentPipeline(FakeLLM(buy(size=10)), parallel=False), notifier,
               EngineConfig(crypto_starting_cash_eur=Decimal("1000"), mode="live"), clock=clock)
    e.initialize()
    with sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "BTC/EUR"
    e.run_cycle("crypto")
    with sf() as s:
        qty = s.scalars(select(Position)).one().qty
    cash = Decimal(e.status_summary()["cash_eur"])
    broker.account = BrokerAccount(cash={"EUR": cash}, positions={"BTC": qty * Decimal("0.999")})
    assert reconcile(e)[0].status == "ok"
    broker.account.positions = {"BTC": qty / 2}
    assert reconcile(e)[0].status == "mismatch"


def test_broker_unavailable_is_recorded(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, broker, _ = setup(sf, market, notifier, clock)
    broker.fail = True
    [rec] = reconcile(e)
    assert rec.status == "error"
    assert status(e) == "running"
    assert any("Conciliació fallida" in t for t, _, _ in notifier.sent)


def test_simulated_brokers_are_skipped(engine) -> None:  # type: ignore[no-untyped-def]
    assert reconcile(engine) == []


def test_api_reconcile(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    e, broker, _ = setup(sf, market, notifier, clock)
    broker.account.positions = {}
    with TestClient(create_app(e, TOKEN)) as c:
        out = c.post("/reconcile", headers=H).json()
        assert out[0]["broker"] == "ibkr-live" and out[0]["status"] == "mismatch"
        assert c.get("/reconciliations", headers=H).json()[0]["id"] == out[0]["id"]
        st = c.get("/status", headers=H).json()
        assert st["status"] == "paused" and st["mode"] == "live"
        assert st["reconciliation"]["ibkr-live"]["status"] == "mismatch"
    with sf() as s:
        assert len(list(s.scalars(select(Reconciliation)))) == 1
