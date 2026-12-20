"""Taules de la base de dades: estat del bot, diari de decisions, ordres, cartera i fiscalitat."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import DateTime, TypeDecorator

from inversio.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Desa sempre en UTC i retorna dates amb zona horària (també amb SQLite)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


Money = Numeric(24, 10, asdecimal=True)


class BotState(Base):
    __tablename__ = "bot_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # running | paused | halted (drawdown) | killed (aturada d'emergència)
    status: Mapped[str] = mapped_column(String(16), default="running")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    peak_equity_eur: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class RiskLimitsRow(Base):
    __tablename__ = "risk_limits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    data: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class UniverseAsset(Base):
    __tablename__ = "universe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)
    asset_class: Mapped[str] = mapped_column(String(8))  # stock | etf | crypto
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    name: Mapped[str | None] = mapped_column(String(128), nullable=True)


class Decision(Base):
    """Diari de decisions: tot el raonament dels agents i el veredicte del mòdul de risc."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    cycle_id: Mapped[str] = mapped_column(String(64), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    asset_class: Mapped[str] = mapped_column(String(8))
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(8))  # buy | sell | hold | none (error)
    confidence: Mapped[float | None] = mapped_column(Numeric(6, 4, asdecimal=False), nullable=True)
    size_pct: Mapped[float | None] = mapped_column(Numeric(8, 4, asdecimal=False), nullable=True)
    stop_loss_pct: Mapped[float | None] = mapped_column(Numeric(8, 4, asdecimal=False), nullable=True)
    target_pct: Mapped[float | None] = mapped_column(Numeric(8, 4, asdecimal=False), nullable=True)
    horizon_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    risk_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    asset_class: Mapped[str] = mapped_column(String(8))
    broker: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(4))  # buy | sell
    qty: Mapped[Decimal] = mapped_column(Money)
    limit_price: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(8))
    # pending | filled | cancelled | rejected
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    # agent | stop | target | kill | manual
    source: Mapped[str] = mapped_column(String(8))
    broker_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    filled_qty: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    avg_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    fee: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    eur_per_unit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    decision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stop_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Position(Base):
    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)
    asset_class: Mapped[str] = mapped_column(String(8))
    broker: Mapped[str] = mapped_column(String(16))
    currency: Mapped[str] = mapped_column(String(8))
    qty: Mapped[Decimal] = mapped_column(Money)
    cost_eur: Mapped[Decimal] = mapped_column(Money)  # cost total pendent (comissions incloses)
    stop_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_price: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    last_eur_per_unit: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    last_price_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class CashAccount(Base):
    """Llibre intern de l'efectiu assignat al bot a cada broker, en euros."""

    __tablename__ = "cash_accounts"

    broker: Mapped[str] = mapped_column(String(16), primary_key=True)
    cash_eur: Mapped[Decimal] = mapped_column(Money)


class Lot(Base):
    """Lot fiscal: cada compra (o adquisició per permuta) en crea un."""

    __tablename__ = "tax_lots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    asset_class: Mapped[str] = mapped_column(String(8))
    acquired_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    qty: Mapped[Decimal] = mapped_column(Money)
    remaining_qty: Mapped[Decimal] = mapped_column(Money)
    cost_eur: Mapped[Decimal] = mapped_column(Money)  # cost total del lot, comissions incloses
    # Quantitat d'aquest lot ja usada com a "recompra" per bloquejar pèrdues (regla dels 2 mesos).
    replacement_qty_used: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    # Pèrdua diferida assignada a aquest lot, pendent d'alliberar quan es vengui.
    deferred_loss_eur: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Disposal(Base):
    """Transmissió (venda o permuta) amb el guany/pèrdua calculat per FIFO."""

    __tablename__ = "tax_disposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    asset_class: Mapped[str] = mapped_column(String(8))
    kind: Mapped[str] = mapped_column(String(8), default="sale")  # sale | swap
    disposed_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    qty: Mapped[Decimal] = mapped_column(Money)
    proceeds_eur: Mapped[Decimal] = mapped_column(Money)  # valor de transmissió net de comissions
    cost_eur: Mapped[Decimal] = mapped_column(Money)  # valor d'adquisició (FIFO)
    gain_eur: Mapped[Decimal] = mapped_column(Money)  # resultat econòmic
    # Part de la pèrdua que no es pot integrar encara (regla dels 2 mesos), en positiu.
    blocked_loss_eur: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    blocked_qty: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    # Pèrdues diferides d'anys/vendes anteriors que s'alliberen amb aquesta transmissió, en positiu.
    released_loss_eur: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    wash_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    matches: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    @property
    def computable_eur(self) -> Decimal:
        """Guany/pèrdua que s'integra a la base de l'estalvi de l'any de la transmissió."""
        return self.gain_eur + self.blocked_loss_eur - self.released_loss_eur


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    taken_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    equity_eur: Mapped[Decimal] = mapped_column(Money)
    cash_eur: Mapped[Decimal] = mapped_column(Money)
    stock_value_eur: Mapped[Decimal] = mapped_column(Money)
    crypto_value_eur: Mapped[Decimal] = mapped_column(Money)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(256), unique=True)
    platform: Mapped[str] = mapped_column(String(16), default="ios")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BacktestRun(Base):
    __tablename__ = "backtests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="running")  # running | done | error
    progress: Mapped[float] = mapped_column(Numeric(6, 4, asdecimal=False), default=0.0)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Reconciliation(Base):
    """Conciliació de la cartera interna amb el compte real d'un broker."""

    __tablename__ = "reconciliations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    broker: Mapped[str] = mapped_column(String(16))
    # ok | warning (diferències no perilloses) | mismatch (bloqueja compres) | error (sense dades)
    status: Mapped[str] = mapped_column(String(12))
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class WeeklyReview(Base):
    """Autoavaluació setmanal de l'agent."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    period_start: Mapped[datetime] = mapped_column(UTCDateTime)
    period_end: Mapped[datetime] = mapped_column(UTCDateTime)
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # punts forts, febleses, lliçons
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # dades objectives del període
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ChangeProposal(Base):
    """Proposta de canvi d'una autoavaluació. Mai s'aplica sense l'aprovació de l'usuari."""

    __tablename__ = "change_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    kind: Mapped[str] = mapped_column(String(12))  # risk_limit | universe | lesson
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    rationale: Mapped[str] = mapped_column(Text, default="")
    # pending | approved | rejected | invalid | revoked (lliçó retirada)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    status_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ChatConversation(Base):
    """Conversa del xat de l'app (tutor d'inversió, només de lectura)."""

    __tablename__ = "chat_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    title: Mapped[str] = mapped_column(String(120), default="Nova conversa")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(Integer, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    role: Mapped[str] = mapped_column(String(10))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
