"""Fakes per als tests: cap accés a la xarxa ni crides reals a Claude."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from inversio.agents.llm import LLMUnavailable
from inversio.agents.schemas import AnalystReport, TradeDecision, WeeklyReviewOutput
from inversio.brokers.base import BrokerAccount
from inversio.brokers.simulated import SimulatedBroker
from inversio.data.market import Bar, NewsItem, Quote


class FakeMarket:
    def __init__(self) -> None:
        self.prices: dict[str, Decimal] = {"AAPL": Decimal("100"), "BTC/EUR": Decimal("50000"), "SPY": Decimal("500")}
        self.currencies: dict[str, str] = {"AAPL": "USD", "SPY": "USD", "BTC/EUR": "EUR"}
        self.fx: dict[str, Decimal] = {"EUR": Decimal(1), "USD": Decimal("0.9")}
        self.news_items: list[NewsItem] = [NewsItem("Titular", "Resum", "test", None)]

    def history(self, symbol: str, asset_class: str, days: int = 300) -> list[Bar]:
        p = float(self.prices[symbol])
        start = date(2026, 1, 1)
        return [Bar(start + timedelta(days=i), p, p * 1.01, p * 0.99, p * (0.9 + i / 1000), 1000) for i in range(days)]

    def quote(self, symbol: str, asset_class: str) -> Quote:
        return Quote(self.prices[symbol], self.currencies.get(symbol, "USD"))

    def news(self, symbol: str, asset_class: str, limit: int = 10) -> list[NewsItem]:
        return self.news_items

    def fundamentals(self, symbol: str) -> dict[str, Any]:
        return {"trailingPE": 25}

    def eur_per_unit(self, currency: str) -> Decimal:
        return self.fx[currency]


class FakeLLM:
    """Retorna informes neutres i la decisió configurada; pot simular un refús."""

    model = "fake"

    def __init__(self, decision: TradeDecision | None = None, fail: bool = False):
        self.decision = decision or hold()
        self.review = WeeklyReviewOutput(summary="Setmana tranquil·la", went_well=[], went_wrong=[], proposals=[])
        self.fail = fail
        self.calls: list[dict[str, Any]] = []
        self.chat_answer = "Un stop-loss és una ordre per limitar pèrdues."
        self.chat_calls: list[dict[str, Any]] = []

    def chat(self, *, system: str, messages: list[dict[str, str]]) -> str:
        self.chat_calls.append({"system": system, "messages": messages})
        if self.fail:
            raise LLMUnavailable("El model ha declinat respondre.")
        return self.chat_answer

    def parse(self, *, system: str, user: str, output_model: type[BaseModel]) -> Any:
        self.calls.append({"system": system, "user": user, "model": output_model.__name__})
        if self.fail:
            raise LLMUnavailable("El model ha declinat la petició (categoria: test).")
        if output_model is WeeklyReviewOutput:
            return self.review
        if output_model is AnalystReport:
            return AnalystReport(
                signal="bullish", score=0.5, confidence=0.7, summary="Bé", key_points=["a"], risks=["b"]
            )
        return self.decision


def hold() -> TradeDecision:
    return TradeDecision(
        action="hold", confidence=0.5, position_size_pct=0, stop_loss_pct=5, target_pct=10, horizon_days=10,
        rationale="Esperar",
    )


def buy(size: float = 8, confidence: float = 0.8, stop: float = 5, target: float = 12) -> TradeDecision:
    return TradeDecision(
        action="buy", confidence=confidence, position_size_pct=size, stop_loss_pct=stop, target_pct=target,
        horizon_days=15, rationale="Tendència alcista",
    )


def sell(confidence: float = 0.8) -> TradeDecision:
    return TradeDecision(
        action="sell", confidence=confidence, position_size_pct=0, stop_loss_pct=5, target_pct=0, horizon_days=0,
        rationale="Deteriorament",
    )


class FakeNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict[str, Any] | None]] = []

    def notify(self, title: str, body: str, data: dict[str, Any] | None = None) -> None:
        self.sent.append((title, body, data))


class FakeLiveBroker(SimulatedBroker):
    """Broker "real" per als tests: executa com el simulat i retorna un compte configurable."""

    def __init__(self, name: str, market: FakeMarket, clock: Any = None):
        super().__init__(name, market, Decimal("0.001"), clock)
        self.account = BrokerAccount(cash={}, positions={})
        self.fail = False

    def account_snapshot(self) -> BrokerAccount:
        if self.fail:
            raise ConnectionError("IB Gateway desconnectat")
        return self.account
