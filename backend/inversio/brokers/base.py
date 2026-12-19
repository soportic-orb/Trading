"""Interfície comuna dels brokers. Només ordres limitades i només compres/vendes al comptat."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol

Side = Literal["buy", "sell"]
OrderStatus = Literal["pending", "filled", "cancelled", "rejected"]


@dataclass
class Fill:
    qty: Decimal
    avg_price: Decimal  # moneda local
    fee: Decimal  # moneda local
    filled_at: datetime


@dataclass
class BrokerOrder:
    broker_order_id: str
    status: OrderStatus
    fill: Fill | None = None
    message: str | None = None


class Broker(Protocol):
    name: str

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder: ...

    def order_status(self, broker_order_id: str) -> BrokerOrder: ...

    def cancel(self, broker_order_id: str) -> None: ...

    def lot_step(self, symbol: str, asset_class: str) -> Decimal: ...


class OrderValidationError(ValueError):
    pass


def validate_order(side: str, qty: Decimal, limit_price: Decimal | None) -> None:
    """Salvaguarda final abans d'enviar res al broker."""
    if side not in ("buy", "sell"):
        raise OrderValidationError(f"Costat d'ordre no vàlid: {side}")
    if limit_price is None or limit_price <= 0:
        raise OrderValidationError("Només s'admeten ordres limitades amb preu positiu (mai a mercat).")
    if qty <= 0:
        raise OrderValidationError("La quantitat ha de ser positiva.")
