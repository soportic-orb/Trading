import math
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from inversio.agents.pipeline import AgentPipeline
from inversio.backtest import (
    BacktestAsset,
    BacktestConfig,
    BacktestService,
    agents_strategy,
    estimated_llm_calls,
    run_backtest,
    sma_strategy,
)
from inversio.data.market import Bar, NewsItem, Quote
from tests.fakes import FakeLLM, buy

TODAY = date(2026, 12, 1)


class HistMarket:
    """Sèries sintètiques deterministes: AAA puja, BBB baixa, SPY puja suaument."""

    def __init__(self) -> None:
        self.history_calls: list[tuple[str, str]] = []

    def _bars(self, f: Any, days: int) -> list[Bar]:
        start = TODAY - timedelta(days=days)
        out = []
        for i in range(days):
            c = f(i)
            out.append(Bar(start + timedelta(days=i), c * 0.998, c * 1.01, c * 0.99, c, 1000))
        return out

    def history(self, symbol: str, asset_class: str, days: int = 300) -> list[Bar]:
        self.history_calls.append((symbol, asset_class))
        curves = {
            "AAA": lambda i: 50 + i * 0.1 + 2 * math.sin(i / 7),
            "BBB": lambda i: 200 - i * 0.15 + 3 * math.sin(i / 5),
            "SPY": lambda i: 400 + i * 0.2,
            "EURUSD=X": lambda i: 1.10,
        }
        return self._bars(curves[symbol], days)

    def quote(self, symbol: str, asset_class: str) -> Quote:
        return Quote(Decimal(100), "USD")

    def news(self, symbol: str, asset_class: str, limit: int = 10) -> list[NewsItem]:
        raise AssertionError("El backtest no ha de llegir notícies actuals")

    def fundamentals(self, symbol: str) -> dict[str, Any]:
        raise AssertionError("El backtest no ha de llegir fonaments actuals")

    def eur_per_unit(self, currency: str) -> Decimal:
        raise AssertionError("El backtest ha de fer servir el tipus de canvi històric")


def cfg(**kw: Any) -> BacktestConfig:
    base: dict[str, Any] = dict(
        assets=[BacktestAsset(symbol="AAA", asset_class="stock"), BacktestAsset(symbol="BBB", asset_class="stock")],
        start=date(2026, 3, 1), end=date(2026, 11, 1), step_days=7, strategy="sma",
        knowledge_cutoff=date(2026, 6, 1),
    )
    base.update(kw)
    return BacktestConfig(**base)


def test_sma_backtest_metrics_and_cutoff_split() -> None:
    r = run_backtest(cfg(), HistMarket(), sma_strategy, today=TODAY)
    m = r["metrics"]
    assert m["strategy"]["all"]["return_pct"] is not None
    assert m["benchmark"]["all"]["return_pct"] > 0
    assert m["strategy"]["before_cutoff"]["end"] < "2026-06-01" <= m["strategy"]["after_cutoff"]["start"]
    assert any(t["symbol"] == "AAA" and t["side"] == "buy" for t in r["trades"])
    assert not any(t["symbol"] == "BBB" and t["side"] == "buy" for t in r["trades"])  # baixista: no compra
    assert r["curve"][0]["equity"] == pytest.approx(10000)
    assert r["curve"][0]["benchmark"] == pytest.approx(10000)


def test_no_lookahead_orders_fill_next_day() -> None:
    r = run_backtest(cfg(), HistMarket(), sma_strategy, today=TODAY)
    first_buy = next(t for t in r["trades"] if t["side"] == "buy")
    # La primera decisió és el dia d'inici; l'execució ha de ser posterior.
    assert first_buy["date"] > "2026-03-01"


def test_decider_only_sees_past_bars() -> None:
    seen: list[tuple[date, date]] = []

    def spy(symbol: str, cls: str, bars: list[Bar], pos: Any) -> Any:
        seen.append((bars[-1].day, max(b.day for b in bars)))
        return None

    run_backtest(cfg(), HistMarket(), spy, today=TODAY)
    assert seen and all(last == mx for last, mx in seen)


def test_agents_strategy_anonymized_technical_only() -> None:
    llm = FakeLLM(decision=buy(size=5))
    decide = agents_strategy(AgentPipeline(llm, parallel=False), anonymize=True)
    r = run_backtest(cfg(end=date(2026, 4, 1)), HistMarket(), decide, today=TODAY)
    assert r["trades"]
    systems = {c["model"] for c in llm.calls}
    assert systems == {"AnalystReport", "TradeDecision"}
    users = " ".join(c["user"] for c in llm.calls)
    assert "AAA" not in users and "BBB" not in users and "ACTIU_A" in users
    assert "2026-" not in users  # sense dates reals
    assert len([c for c in llm.calls if c["model"] == "AnalystReport"]) == len(
        [c for c in llm.calls if c["model"] == "TradeDecision"]
    )


def test_refusals_counted_no_trades() -> None:
    decide = agents_strategy(AgentPipeline(FakeLLM(fail=True), parallel=False), anonymize=True)
    r = run_backtest(cfg(end=date(2026, 4, 1)), HistMarket(), decide, today=TODAY)
    assert r["trades"] == [] and r["decisions_without_answer"] == r["decisions"] > 0


def test_estimated_calls() -> None:
    assert estimated_llm_calls(cfg(strategy="sma")) == 0
    assert estimated_llm_calls(cfg(strategy="agents", start=date(2026, 1, 1), end=date(2026, 1, 15), step_days=7)) == 12


def test_api_backtests(engine, sf) -> None:  # type: ignore[no-untyped-def]
    from inversio.api.app import create_app

    svc = BacktestService(sf, HistMarket(), engine.pipeline, "fake", date(2026, 6, 1))
    token = "x" * 20
    h = {"Authorization": f"Bearer {token}"}
    import inversio.backtest as bt

    real = bt.run_backtest
    bt.run_backtest = lambda c, m, d, p=None: real(c, m, d, p, today=TODAY)  # type: ignore[assignment]
    try:
        with TestClient(create_app(engine, token, backtests=svc)) as c:
            body = {
                "assets": [{"symbol": "AAA", "asset_class": "stock"}],
                "start": "2026-03-01", "end": "2026-10-01", "strategy": "agents",
            }
            r = c.post("/backtests", headers=h, json=body)
            assert r.status_code == 409 and r.json()["detail"]["estimated_llm_calls"] > 0
            r = c.post("/backtests", headers=h, json=body | {"strategy": "sma"})
            assert r.status_code == 202
            svc.last_future.result(timeout=10)
            rid = r.json()["id"]
            lst = c.get("/backtests", headers=h).json()
            assert lst[0]["id"] == rid and lst[0]["status"] == "done"
            full = c.get(f"/backtests/{rid}", headers=h).json()
            assert full["result"]["curve"] and full["config"]["knowledge_cutoff"] == "2026-06-01"
            assert c.get("/backtests/999", headers=h).status_code == 404
            bad = body | {"strategy": "sma", "end": "2026-01-01"}
            assert c.post("/backtests", headers=h, json=bad).status_code == 422
    finally:
        bt.run_backtest = real  # type: ignore[assignment]
