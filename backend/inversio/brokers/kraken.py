"""Kraken (cripto) amb `ccxt`. Només per al mode live (Fase 3); en paper es fa servir el broker
simulat. Només ordres limitades al comptat: cap marge, palanquejament ni retirada de fons."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from inversio.brokers.base import BrokerOrder, Fill, Side, validate_order


class KrakenBroker:
    name = "kraken"

    def __init__(self, api_key: str, api_secret: str, exchange: Any = None):
        if exchange is None:
            import ccxt

            exchange = ccxt.kraken({"apiKey": api_key, "secret": api_secret, "enableRateLimit": True})
        self.ex = exchange
        self._symbols: dict[str, str] = {}

    def lot_step(self, symbol: str, asset_class: str) -> Decimal:
        return Decimal("0.00000001")

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder:
        validate_order(side, qty, limit_price)
        # Sense paràmetres de marge ("leverage"): només comptat.
        o = self.ex.create_order(symbol, "limit", side, float(qty), float(limit_price), {})
        self._symbols[str(o["id"])] = symbol
        return self._to_broker_order(o)

    def _to_broker_order(self, o: dict[str, Any]) -> BrokerOrder:
        status = o.get("status")
        oid = str(o["id"])
        if status == "closed":
            fee = Decimal(str((o.get("fee") or {}).get("cost") or 0))
            ts = o.get("lastTradeTimestamp") or o.get("timestamp")
            when = datetime.fromtimestamp(ts / 1000, UTC) if ts else datetime.now(UTC)
            return BrokerOrder(
                oid,
                "filled",
                Fill(Decimal(str(o["filled"])), Decimal(str(o.get("average") or o["price"])), fee, when),
            )
        if status in ("canceled", "cancelled", "expired", "rejected"):
            return BrokerOrder(oid, "cancelled", message=status)
        return BrokerOrder(oid, "pending")

    def order_status(self, broker_order_id: str) -> BrokerOrder:
        o = self.ex.fetch_order(broker_order_id, self._symbols.get(broker_order_id))
        return self._to_broker_order(o)

    def cancel(self, broker_order_id: str) -> None:
        self.ex.cancel_order(broker_order_id, self._symbols.get(broker_order_id))
