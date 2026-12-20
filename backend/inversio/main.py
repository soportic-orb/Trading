"""Punt d'entrada: `uvicorn inversio.main:app`."""

import logging

from fastapi import FastAPI

from inversio.agents.llm import ClaudeLLM
from inversio.agents.pipeline import AgentPipeline
from inversio.api.app import create_app
from inversio.backtest import BacktestService
from inversio.brokers.base import Broker
from inversio.brokers.ibkr import IBKRBroker
from inversio.brokers.kraken import KrakenBroker
from inversio.brokers.simulated import SimulatedBroker
from inversio.chat import ChatService
from inversio.config import Settings, get_settings
from inversio.data.market import LiveMarketData
from inversio.db import init_db, make_engine, make_session_factory
from inversio.engine import Engine, EngineConfig, Group
from inversio.notifications import ExpoNotifier
from inversio.review import WeeklyReviewer
from inversio.scheduler import build_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


def build(settings: Settings) -> FastAPI:
    db_engine = make_engine(settings.database_url)
    init_db(db_engine)
    sf = make_session_factory(db_engine)
    market = LiveMarketData(finnhub_api_key=settings.finnhub_api_key)

    live = settings.trading_mode == "live"
    brokers: dict[Group, Broker] = {}
    if live:
        # Settings ja ha validat la confirmació explícita, el compte real i el sostre de capital.
        brokers["stock"] = IBKRBroker(
            settings.ib_host, settings.ib_port, settings.ib_client_id, live=True, account=settings.ib_account
        )
        if settings.kraken_enabled:
            brokers["crypto"] = KrakenBroker(settings.kraken_api_key, settings.kraken_api_secret)
        else:
            log.warning("Mode live sense claus de Kraken: el bot no operarà cripto.")
    else:
        if settings.stock_broker == "ibkr":
            brokers["stock"] = IBKRBroker(
                settings.ib_host, settings.ib_port, settings.ib_client_id, account=settings.ib_account or None
            )
        else:
            brokers["stock"] = SimulatedBroker("paper-stock", market, settings.paper_fee_rate)
        # En paper, la cripto sempre es simula amb preus reals.
        brokers["crypto"] = SimulatedBroker("paper-crypto", market, settings.paper_fee_rate)

    llm = ClaudeLLM(settings.anthropic_model, settings.anthropic_effort, settings.anthropic_max_tokens)
    pipeline = AgentPipeline(llm)
    notifier = ExpoNotifier(sf, settings.expo_push_url)
    engine = Engine(
        sf,
        market,
        brokers,
        pipeline,
        notifier,
        EngineConfig(
            stock_starting_cash_eur=settings.stock_starting_cash_eur,
            crypto_starting_cash_eur=settings.crypto_starting_cash_eur,
            slippage=settings.limit_slippage,
            timezone=settings.timezone,
            model_name=settings.anthropic_model,
            mode=settings.trading_mode,
            max_order_eur=settings.live_max_order_eur if live else None,
        ),
    )
    engine.initialize()
    if live:
        log.warning("MODE LIVE ACTIU: el bot opera amb diners reals (màx. %s €).", settings.live_max_capital_eur)
        notifier.notify(
            "Mode live actiu",
            f"El bot opera amb diners reals (capital màxim {settings.live_max_capital_eur} €).",
            {"type": "live"},
        )

    reviewer = WeeklyReviewer(engine, llm, settings.anthropic_model)
    scheduler = build_scheduler(engine, settings.timezone, reviewer) if settings.enable_scheduler else None
    return create_app(
        engine,
        settings.api_token,
        backtests=BacktestService(sf, market, pipeline, settings.anthropic_model, settings.model_knowledge_cutoff),
        reviewer=reviewer,
        chat=ChatService(engine, ClaudeLLM(settings.chat_model, settings.chat_effort, settings.chat_max_tokens)),
        on_startup=scheduler.start if scheduler else None,
        on_shutdown=(lambda: scheduler.shutdown(wait=False)) if scheduler else None,
    )


app = build(get_settings())
