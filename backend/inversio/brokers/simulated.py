"""Broker simulat amb preus reals (paper trading). Una ordre limitada s'executa al preu de mercat
si aquest és igual o millor que el límit; si no, queda pendent i es revisa a cada consulta."""

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from inversio.brokers.base import BrokerOrder, Fill, Side, validate_order
from inversio.data.market import MarketData


@dataclass
class _SimOrder:
    symbol: str
    asset_class: str
    side: Side
    qty: Decimal
    limit_price: Decimal
    status: str = "pending"
    fill: Fill | None = None


class SimulatedBroker:
    def __init__(
        self,
        name: str,
        market: MarketData,
        fee_rate: Decimal = Decimal("0.001"),
        clock: Callable[[], datetime] | None = None,
    ):
        self.name = name
        self.clock = clock or (lambda: datetime.now(UTC))
        self.market = market
        self.fee_rate = fee_rate
        self._orders: dict[str, _SimOrder] = {}
        self._ids = itertools.count(1)

    def lot_step(self, symbol: str, asset_class: str) -> Decimal:
        return Decimal("0.00000001") if asset_class == "crypto" else Decimal(1)

    def _try_fill(self, o: _SimOrder) -> None:
        if o.status != "pending":
            return
        price = self.market.quote(o.symbol, o.asset_class).price
        marketable = price <= o.limit_price if o.side == "buy" else price >= o.limit_price
        if marketable:
            fee = (o.qty * price * self.fee_rate).quantize(Decimal("0.0001"))
            o.fill = Fill(qty=o.qty, avg_price=price, fee=fee, filled_at=self.clock())
            o.status = "filled"

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder:
        validate_order(side, qty, limit_price)
        oid = f"{self.name}-{next(self._ids)}"
        o = _SimOrder(symbol, asset_class, side, qty, limit_price)
        self._orders[oid] = o
        self._try_fill(o)
        return BrokerOrder(oid, o.status, o.fill)  # type: ignore[arg-type]

    def order_status(self, broker_order_id: str) -> BrokerOrder:
        o = self._orders.get(broker_order_id)
        if o is None:
            # Ordres perdudes en reiniciar el procés: es consideren cancel·lades.
            return BrokerOrder(broker_order_id, "cancelled", message="Ordre desconeguda (reinici)")
        self._try_fill(o)
        return BrokerOrder(broker_order_id, o.status, o.fill)  # type: ignore[arg-type]

    def cancel(self, broker_order_id: str) -> None:
        o = self._orders.get(broker_order_id)
        if o and o.status == "pending":
            o.status = "cancelled"
