"""Kraken (cripto) amb `ccxt`. Només en mode live; en paper es fa servir el broker simulat.

Només ordres limitades al comptat: cap marge, palanquejament ni retirada de fons. A més de crear
la clau d'API sense permís de retirada, el client de ccxt s'embolcalla amb `GuardedExchange`,
que bloqueja qualsevol mètode de retirada, transferència, marge o derivats.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from inversio.brokers.base import BrokerAccount, BrokerOrder, Fill, Side, validate_order

# Mètodes de ccxt que el bot no pot fer servir mai.
_FORBIDDEN = re.compile(r"withdraw|transfer|deposit|margin|leverage|borrow|repay|position|future|swap|option", re.I)


class ForbiddenOperation(RuntimeError):
    pass


class GuardedExchange:
    """Embolcall del client de ccxt que només deixa passar les operacions permeses."""

    def __init__(self, exchange: Any):
        object.__setattr__(self, "_ex", exchange)

    def __getattr__(self, name: str) -> Any:
        if _FORBIDDEN.search(name):
            raise ForbiddenOperation(f"Operació prohibida al bot: {name}")
        return getattr(self._ex, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise ForbiddenOperation("No es pot modificar el client del broker.")


class KrakenBroker:
    name = "kraken"

    def __init__(self, api_key: str, api_secret: str, exchange: Any = None):
        if exchange is None:
            import ccxt

            exchange = ccxt.kraken({"apiKey": api_key, "secret": api_secret, "enableRateLimit": True})
        self.ex = GuardedExchange(exchange)
        self._markets: dict[str, Any] | None = None

    def _market(self, symbol: str) -> dict[str, Any]:
        if self._markets is None:
            self._markets = self.ex.load_markets()
        m = self._markets.get(symbol)
        if m is None:
            raise ValueError(f"Parell desconegut a Kraken: {symbol}")
        if not m.get("spot", True):
            raise ForbiddenOperation(f"{symbol} no és un mercat al comptat.")
        return m

    def lot_step(self, symbol: str, asset_class: str) -> Decimal:
        try:
            p = self._market(symbol).get("precision", {}).get("amount")
        except Exception:
            return Decimal("0.00000001")
        if p is None:
            return Decimal("0.00000001")
        p = Decimal(str(p))
        # ccxt pot donar la precisió com a decimals (8) o com a pas (0.00000001).
        return Decimal(1).scaleb(-int(p)) if p >= 1 else p

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder:
        validate_order(side, qty, limit_price)
        self._market(symbol)
        amount = Decimal(str(self.ex.amount_to_precision(symbol, float(qty))))
        price = Decimal(str(self.ex.price_to_precision(symbol, float(limit_price))))
        validate_order(side, amount, price)
        # Sense paràmetres addicionals: ordre limitada al comptat, sense marge ni palanquejament.
        o = self.ex.create_order(symbol, "limit", side, float(amount), float(price), {})
        return self._to_broker_order(o)

    def _to_broker_order(self, o: dict[str, Any]) -> BrokerOrder:
        status = o.get("status")
        oid = str(o["id"])
        filled = Decimal(str(o.get("filled") or 0))
        if status == "closed" or (status in ("canceled", "cancelled", "expired") and filled > 0):
            fee = Decimal(str((o.get("fee") or {}).get("cost") or 0))
            ts = o.get("lastTradeTimestamp") or o.get("timestamp")
            when = datetime.fromtimestamp(ts / 1000, UTC) if ts else datetime.now(UTC)
            return BrokerOrder(
                oid,
                "filled",
                Fill(filled, Decimal(str(o.get("average") or o["price"])), fee, when),
            )
        if status in ("canceled", "cancelled", "expired", "rejected"):
            return BrokerOrder(oid, "cancelled", message=status)
        return BrokerOrder(oid, "pending")

    def order_status(self, broker_order_id: str) -> BrokerOrder:
        # A Kraken el símbol és opcional per consultar una ordre (sobreviu als reinicis).
        return self._to_broker_order(self.ex.fetch_order(broker_order_id))

    def cancel(self, broker_order_id: str) -> None:
        self.ex.cancel_order(broker_order_id)

    def account_snapshot(self) -> BrokerAccount:
        bal = self.ex.fetch_balance()
        total: dict[str, Any] = bal.get("total") or {}
        fiat = {"EUR", "USD", "GBP", "CHF", "CAD", "JPY", "AUD"}
        cash = {c: Decimal(str(v)) for c, v in total.items() if c in fiat and v is not None}
        positions = {c: Decimal(str(v)) for c, v in total.items() if c not in fiat and v}
        return BrokerAccount(cash=cash, positions=positions)
