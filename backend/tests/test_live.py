"""Mode live: portes de configuració, salvaguardes dels brokers i separació paper/live."""

from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from inversio.agents.pipeline import AgentPipeline
from inversio.brokers.ibkr import check_accounts, round_to_tick
from inversio.brokers.kraken import ForbiddenOperation, KrakenBroker
from inversio.config import LIVE_CONFIRMATION_PHRASE, Settings
from inversio.engine import Engine, EngineConfig
from inversio.models import Order, UniverseAsset
from inversio.risk import PortfolioView, Proposal, RiskLimits, RiskManager
from tests.fakes import FakeLiveBroker, FakeLLM, buy

LIVE_OK = {
    "trading_mode": "live",
    "live_confirmation": LIVE_CONFIRMATION_PHRASE,
    "stock_broker": "ibkr",
    "ib_account": "U1234567",
    "live_max_capital_eur": Decimal("1000"),
    "stock_starting_cash_eur": Decimal("800"),
    "crypto_starting_cash_eur": Decimal("200"),
    "kraken_api_key": "k",
    "kraken_api_secret": "s",
}


def settings(**kw):  # type: ignore[no-untyped-def]
    return Settings(_env_file=None, **(LIVE_OK | kw))


# ------------------------------------------------------------------ configuració


def test_paper_is_default() -> None:
    assert Settings(_env_file=None).trading_mode == "paper"


def test_live_accepted_with_explicit_config() -> None:
    assert settings().trading_mode == "live"


@pytest.mark.parametrize(
    "override, message",
    [
        ({"live_confirmation": ""}, "LIVE_CONFIRMATION"),
        ({"live_confirmation": "si"}, "LIVE_CONFIRMATION"),
        ({"stock_broker": "simulated"}, "STOCK_BROKER"),
        ({"ib_account": ""}, "IB_ACCOUNT"),
        ({"ib_account": "DU999"}, "IB_ACCOUNT"),
        ({"stock_starting_cash_eur": Decimal("900")}, "supera"),
        ({"live_max_capital_eur": Decimal("50000"), "stock_starting_cash_eur": Decimal("800")}, "LIVE_MAX_CAPITAL_EUR"),
        ({"live_max_order_eur": Decimal("5000")}, "LIVE_MAX_ORDER_EUR"),
    ],
)
def test_live_blocked_without_guards(override, message) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValidationError, match=message):
        settings(**override)


def test_crypto_capital_ignored_without_kraken() -> None:
    s = settings(kraken_api_key="", crypto_starting_cash_eur=Decimal("5000"))
    assert not s.kraken_enabled


# ------------------------------------------------------------------ IBKR


def test_ibkr_account_checks() -> None:
    check_accounts(["DU1"], live=False, account=None)
    check_accounts(["U1", "U2"], live=True, account="U2")
    with pytest.raises(RuntimeError, match="paper"):
        check_accounts(["U1"], live=False, account=None)
    with pytest.raises(RuntimeError, match="paper"):
        check_accounts(["DU1"], live=True, account="DU1")
    with pytest.raises(RuntimeError, match="no és entre"):
        check_accounts(["U1"], live=True, account="U9")
    with pytest.raises(RuntimeError):
        check_accounts([], live=True, account="U1")


def test_ibkr_price_rounded_to_tick() -> None:
    assert round_to_tick(Decimal("100.2049")) == Decimal("100.20")
    assert round_to_tick(Decimal("100.2051")) == Decimal("100.21")


# ------------------------------------------------------------------ Kraken


class FakeCcxt:
    def __init__(self) -> None:
        self.created: list[tuple] = []  # type: ignore[type-arg]
        self.withdrawn = False
        self.order = {"id": "O1", "status": "open", "filled": 0, "price": 50000}

    def load_markets(self):  # type: ignore[no-untyped-def]
        return {"BTC/EUR": {"spot": True, "precision": {"amount": 1e-08, "price": 0.1}},
                "BTC/EUR:EUR": {"spot": False, "precision": {"amount": 0.0001}}}

    def amount_to_precision(self, symbol, amount):  # type: ignore[no-untyped-def]
        return f"{amount:.8f}"

    def price_to_precision(self, symbol, price):  # type: ignore[no-untyped-def]
        return f"{price:.1f}"

    def create_order(self, *args):  # type: ignore[no-untyped-def]
        self.created.append(args)
        return self.order

    def fetch_order(self, oid, symbol=None):  # type: ignore[no-untyped-def]
        return self.order

    def withdraw(self, *args):  # type: ignore[no-untyped-def]
        self.withdrawn = True

    def fetch_balance(self):  # type: ignore[no-untyped-def]
        return {"total": {"EUR": 150.5, "BTC": 0.002, "ETH": 0.0, "USD": None}}


def test_kraken_blocks_forbidden_operations() -> None:
    fake = FakeCcxt()
    k = KrakenBroker("", "", exchange=fake)
    for name in ("withdraw", "transfer", "fetch_positions", "set_leverage", "set_margin_mode", "fetch_deposit_address"):
        with pytest.raises(ForbiddenOperation):
            getattr(k.ex, name)
    with pytest.raises(ForbiddenOperation):
        k.ex.apiKey = "altra"
    assert not fake.withdrawn


def test_kraken_limit_order_spot_only() -> None:
    fake = FakeCcxt()
    k = KrakenBroker("", "", exchange=fake)
    assert k.lot_step("BTC/EUR", "crypto") == Decimal("1E-8")
    res = k.place_limit_order(symbol="BTC/EUR", asset_class="crypto", side="buy", qty=Decimal("0.0012345678"),
                              limit_price=Decimal("50123.456"), currency="EUR")
    assert res.status == "pending"
    sym, typ, side, amount, price, params = fake.created[0]
    assert (sym, typ, side, params) == ("BTC/EUR", "limit", "buy", {})
    assert amount == 0.00123457 and price == 50123.5
    with pytest.raises(ForbiddenOperation):
        k.place_limit_order(symbol="BTC/EUR:EUR", asset_class="crypto", side="buy", qty=Decimal("1"),
                            limit_price=Decimal("1"), currency="EUR")


def test_kraken_partial_fill_on_cancel_counts_as_filled() -> None:
    fake = FakeCcxt()
    fake.order = {"id": "O1", "status": "canceled", "filled": 0.001, "average": 50000, "price": 50010,
                  "fee": {"cost": 0.13}, "timestamp": 1_700_000_000_000}
    res = KrakenBroker("", "", exchange=fake).order_status("O1")
    assert res.status == "filled" and res.fill is not None
    assert res.fill.qty == Decimal("0.001") and res.fill.fee == Decimal("0.13")


def test_kraken_account_snapshot() -> None:
    acc = KrakenBroker("", "", exchange=FakeCcxt()).account_snapshot()
    assert acc.cash == {"EUR": Decimal("150.5")}
    assert acc.positions == {"BTC": Decimal("0.002")}


# ------------------------------------------------------------------ motor i risc


def live_engine(sf, market, notifier, clock, llm=None):  # type: ignore[no-untyped-def]
    e = Engine(
        sf, market, {"stock": FakeLiveBroker("ibkr-live", market, clock)},
        AgentPipeline(llm or FakeLLM(), parallel=False), notifier,
        EngineConfig(stock_starting_cash_eur=Decimal("1000"), mode="live", max_order_eur=Decimal("250")),
        clock=clock,
    )
    e.initialize()
    return e


def test_live_engine_refuses_paper_database(engine, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    with engine.sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"
    engine.pipeline.llm.decision = buy()
    engine.run_cycle("stock")
    with engine.sf() as s:
        assert s.scalars(select(Order)).first() is not None
    with pytest.raises(RuntimeError, match="altre mode"):
        live_engine(engine.sf, market, notifier, clock)


def test_paper_brokers_rejected_in_live_mode(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    from inversio.brokers.simulated import SimulatedBroker

    e = Engine(sf, market, {"stock": SimulatedBroker("paper-stock", market)}, AgentPipeline(FakeLLM()), notifier,
               EngineConfig(mode="live"), clock=clock)
    with pytest.raises(RuntimeError, match="no correspon"):
        e.initialize()


def test_live_cycle_caps_order_and_skips_crypto(sf, market, notifier, clock) -> None:  # type: ignore[no-untyped-def]
    llm = FakeLLM(buy(size=10))
    e = live_engine(sf, market, notifier, clock, llm)
    with sf.begin() as s:
        for a in s.scalars(select(UniverseAsset)):
            a.enabled = a.symbol == "AAPL"
    out = e.run_cycle("stock")
    assert out["decisions"][0]["approved"] is True
    with sf() as s:
        o = s.scalars(select(Order)).one()
        assert o.broker == "ibkr-live"
        assert o.qty * o.limit_price * Decimal("0.9") <= Decimal("250")
    assert e.status_summary()["mode"] == "live"
    assert "broker" in e.run_cycle("crypto")["skipped"]


def test_risk_max_order_eur() -> None:
    view = PortfolioView(Decimal("10000"), Decimal("10000"), {}, {}, Decimal(0), Decimal("10000"), Decimal("10000"), 0)
    p = Proposal("AAPL", "stock", "buy", 0.9, 10, 5, 10, Decimal("10"), Decimal("1"))
    v = RiskManager(RiskLimits(), Decimal("0"), max_order_eur=Decimal("250")).evaluate(p, view)
    assert v.approved and v.qty * Decimal("10") <= Decimal("250")
    assert any("per ordre" in r for r in v.reasons)
    assert RiskManager(RiskLimits(), Decimal("0")).evaluate(p, view).qty == 99
