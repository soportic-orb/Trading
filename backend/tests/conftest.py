from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from inversio.agents.pipeline import AgentPipeline
from inversio.brokers.simulated import SimulatedBroker
from inversio.db import init_db, make_engine, make_session_factory
from inversio.engine import Engine, EngineConfig
from tests.fakes import FakeLLM, FakeMarket, FakeNotifier


class Clock:
    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def sf() -> sessionmaker[Session]:
    eng = make_engine("sqlite://")
    init_db(eng)
    return make_session_factory(eng)


@pytest.fixture
def session(sf: sessionmaker[Session]):  # type: ignore[no-untyped-def]
    with sf() as s:
        yield s
        s.rollback()


@pytest.fixture
def market() -> FakeMarket:
    return FakeMarket()


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def notifier() -> FakeNotifier:
    return FakeNotifier()


@pytest.fixture
def clock() -> Clock:
    return Clock(datetime(2026, 3, 10, 15, 0, tzinfo=UTC))


@pytest.fixture
def engine(sf, market, llm, notifier, clock) -> Engine:  # type: ignore[no-untyped-def]
    brokers = {
        "stock": SimulatedBroker("paper-stock", market, Decimal("0.001"), clock),
        "crypto": SimulatedBroker("paper-crypto", market, Decimal("0.001"), clock),
    }
    e = Engine(
        sf, market, brokers, AgentPipeline(llm, parallel=False), notifier,
        EngineConfig(stock_starting_cash_eur=Decimal("10000"), crypto_starting_cash_eur=Decimal("2000"), model_name="fake"),
        clock=clock,
    )
    e.initialize()
    return e
