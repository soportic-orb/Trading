"""Configuració del sistema, llegida de variables d'entorn (vegeu .env.example)."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- General ---
    trading_mode: Literal["paper", "live"] = "paper"
    timezone: str = "Europe/Madrid"
    database_url: str = "postgresql+psycopg://inversio:inversio@db:5432/inversio"
    api_token: str = ""
    enable_scheduler: bool = True

    # --- IA ---
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    anthropic_max_tokens: int = 16000
    # Tall de coneixement del model (per separar el backtesting dins i fora de mostra).
    # Actualitza-ho si canvies de model.
    model_knowledge_cutoff: date = date(2026, 6, 1)

    # --- Brokers ---
    # "ibkr" fa servir IB Gateway (compte paper); "simulated" és un broker simulat amb preus reals.
    stock_broker: Literal["ibkr", "simulated"] = "ibkr"
    ib_host: str = "ib-gateway"
    ib_port: int = 4004
    ib_client_id: int = 17
    kraken_api_key: str = ""
    kraken_api_secret: str = ""

    # Capital assignat al bot (llibre intern, en euros) per a cada compte.
    stock_starting_cash_eur: Decimal = Decimal("10000")
    crypto_starting_cash_eur: Decimal = Decimal("2000")

    # Marge sobre l'últim preu per a les ordres limitades (0,002 = 0,2 %).
    limit_slippage: Decimal = Decimal("0.002")
    # Comissió simulada per al broker de paper (0,001 = 0,1 %).
    paper_fee_rate: Decimal = Decimal("0.001")

    # --- Dades ---
    finnhub_api_key: str = ""
    fred_api_key: str = ""
    sec_user_agent: str = ""

    # --- Notificacions ---
    expo_push_url: str = "https://exp.host/--/api/v2/push/send"

    @field_validator("trading_mode")
    @classmethod
    def _no_live_yet(cls, v: str) -> str:
        if v == "live":
            raise ValueError(
                "El mode live no està habilitat: arribarà a la Fase 3 i només quan l'usuari ho demani."
            )
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
