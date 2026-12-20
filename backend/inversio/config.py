"""Configuració del sistema, llegida de variables d'entorn (vegeu .env.example)."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Frase exacta que l'usuari ha d'escriure a LIVE_CONFIRMATION per activar el mode live.
LIVE_CONFIRMATION_PHRASE = "ENTENC_QUE_OPERO_AMB_DINERS_REALS"
# Sostre de capital del mode live ("capital petit"). Pujar-lo requereix canviar el codi.
LIVE_HARD_CAP_EUR = Decimal("10000")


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
    # Xat de l'app (tutor, només de lectura): model més barat per defecte.
    chat_model: str = "claude-sonnet-5-5"
    chat_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    chat_max_tokens: int = 8000
    # Tall de coneixement del model (per separar el backtesting dins i fora de mostra).
    # Actualitza-ho si canvies de model.
    model_knowledge_cutoff: date = date(2026, 6, 1)

    # --- Mode live (Fase 3) ---
    # Cal escriure exactament LIVE_CONFIRMATION_PHRASE per activar-lo.
    live_confirmation: str = ""
    # Capital màxim que el bot pot gestionar en live (suma del capital assignat a cada compte).
    live_max_capital_eur: Decimal = Decimal("1000")
    # Import màxim d'una sola ordre de compra en live.
    live_max_order_eur: Decimal = Decimal("250")

    # --- Brokers ---
    # "ibkr" fa servir IB Gateway; "simulated" és un broker simulat amb preus reals (només paper).
    stock_broker: Literal["ibkr", "simulated"] = "ibkr"
    ib_host: str = "ib-gateway"
    # 4004 = paper i 4003 = live a la imatge gnzsnz/ib-gateway.
    ib_port: int = 4004
    ib_client_id: int = 17
    # Compte d'IBKR on opera el bot. Obligatori en live (no pot ser un compte paper "DU...").
    ib_account: str = ""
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

    @property
    def kraken_enabled(self) -> bool:
        return bool(self.kraken_api_key and self.kraken_api_secret)

    @model_validator(mode="after")
    def _live_guards(self) -> "Settings":
        """El mode live només s'activa amb una configuració explícita i amb capital petit."""
        if self.trading_mode != "live":
            return self
        errors: list[str] = []
        if self.live_confirmation != LIVE_CONFIRMATION_PHRASE:
            errors.append(f"LIVE_CONFIRMATION ha de ser exactament {LIVE_CONFIRMATION_PHRASE}")
        if self.stock_broker != "ibkr":
            errors.append("en live, STOCK_BROKER ha de ser ibkr")
        if not self.ib_account or self.ib_account.upper().startswith("DU"):
            errors.append("en live, IB_ACCOUNT ha de ser el teu compte real d'IBKR (no un compte paper DU...)")
        if not 0 < self.live_max_capital_eur <= LIVE_HARD_CAP_EUR:
            errors.append(f"LIVE_MAX_CAPITAL_EUR ha d'estar entre 0 i {LIVE_HARD_CAP_EUR} €")
        assigned = self.stock_starting_cash_eur + (self.crypto_starting_cash_eur if self.kraken_enabled else 0)
        if assigned > self.live_max_capital_eur:
            errors.append(
                f"el capital assignat ({assigned} €) supera LIVE_MAX_CAPITAL_EUR ({self.live_max_capital_eur} €): "
                "redueix STOCK_STARTING_CASH_EUR i CRYPTO_STARTING_CASH_EUR"
            )
        if not 0 < self.live_max_order_eur <= self.live_max_capital_eur:
            errors.append("LIVE_MAX_ORDER_EUR ha de ser positiu i no superior a LIVE_MAX_CAPITAL_EUR")
        if errors:
            raise ValueError("Mode live bloquejat: " + "; ".join(errors) + ".")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
