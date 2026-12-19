"""Punt d'entrada: `uvicorn inversio.main:app`."""

import logging

from fastapi import FastAPI

from inversio.agents.llm import ClaudeLLM
from inversio.agents.pipeline import AgentPipeline
from inversio.api.app import create_app
from inversio.backtest import BacktestService
from inversio.brokers.base import Broker
from inversio.brokers.ibkr import IBKRBroker
from inversio.brokers.simulated import SimulatedBroker
from inversio.config import Settings, get_settings
from inversio.data.market import LiveMarketData
from inversio.db import init_db, make_engine, make_session_factory
from inversio.engine import Engine, EngineConfig, Group
from inversio.notifications import ExpoNotifier
from inversio.scheduler import build_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def build(settings: Settings) -> FastAPI:
    db_engine = make_engine(settings.database_url)
    init_db(db_engine)
    sf = make_session_factory(db_engine)
    market = LiveMarketData(finnhub_api_key=settings.finnhub_api_key)

    brokers: dict[Group, Broker] = {}
    if settings.stock_broker == "ibkr":
        brokers["stock"] = IBKRBroker(settings.ib_host, settings.ib_port, settings.ib_client_id)
    else:
        brokers["stock"] = SimulatedBroker("paper-stock", market, settings.paper_fee_rate)
    # Fase 1: sempre paper. Kraken (KrakenBroker) només s'habilitarà en mode live (Fase 3).
    brokers["crypto"] = SimulatedBroker("paper-crypto", market, settings.paper_fee_rate)

    llm = ClaudeLLM(settings.anthropic_model, settings.anthropic_effort, settings.anthropic_max_tokens)
    pipeline = AgentPipeline(llm)
    engine = Engine(
        sf,
        market,
        brokers,
        pipeline,
        ExpoNotifier(sf, settings.expo_push_url),
        EngineConfig(
            stock_starting_cash_eur=settings.stock_starting_cash_eur,
            crypto_starting_cash_eur=settings.crypto_starting_cash_eur,
            slippage=settings.limit_slippage,
            timezone=settings.timezone,
            model_name=settings.anthropic_model,
        ),
    )
    engine.initialize()

    scheduler = build_scheduler(engine, settings.timezone) if settings.enable_scheduler else None
    return create_app(
        engine,
        settings.api_token,
        backtests=BacktestService(sf, market, pipeline, settings.anthropic_model, settings.model_knowledge_cutoff),
        on_startup=scheduler.start if scheduler else None,
        on_shutdown=(lambda: scheduler.shutdown(wait=False)) if scheduler else None,
    )


app = build(get_settings())
