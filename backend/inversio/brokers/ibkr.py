"""Interactive Brokers (accions i ETF) amb `ib_async` contra IB Gateway.

A la Fase 1 IB Gateway ha d'estar connectat a un compte PAPER. `ib_async` necessita un bucle
asyncio propi, així que totes les crides passen per un fil dedicat.
"""

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, TypeVar

from inversio.brokers.base import BrokerOrder, Fill, Side, validate_order

log = logging.getLogger(__name__)
R = TypeVar("R")


def _init_loop() -> None:
    asyncio.set_event_loop(asyncio.new_event_loop())


class IBKRBroker:
    name = "ibkr"

    def __init__(self, host: str, port: int, client_id: int):
        self.host, self.port, self.client_id = host, port, client_id
        self._pool = ThreadPoolExecutor(max_workers=1, initializer=_init_loop, thread_name_prefix="ibkr")
        self._ib: Any = None

    def _run(self, fn: Callable[[], R]) -> R:
        return self._pool.submit(fn).result(timeout=60)

    def _conn(self) -> Any:
        from ib_async import IB

        if self._ib is None:
            self._ib = IB()
        if not self._ib.isConnected():
            self._ib.connect(self.host, self.port, clientId=self.client_id, timeout=15)
            accounts = self._ib.managedAccounts()
            # Els comptes paper d'IBKR comencen per "DU".
            if accounts and not all(a.startswith("DU") for a in accounts):
                self._ib.disconnect()
                raise RuntimeError("IB Gateway no està connectat a un compte paper: operació bloquejada.")
        return self._ib

    def lot_step(self, symbol: str, asset_class: str) -> Decimal:
        return Decimal(1)

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder:
        validate_order(side, qty, limit_price)

        def go() -> BrokerOrder:
            from ib_async import LimitOrder, Stock

            ib = self._conn()
            contract = Stock(symbol, "SMART", currency)
            ib.qualifyContracts(contract)
            order = LimitOrder(side.upper(), float(qty), float(limit_price), tif="DAY", outsideRth=False)
            trade = ib.placeOrder(contract, order)
            ib.sleep(2)
            return self._to_broker_order(trade)

        return self._run(go)

    def _to_broker_order(self, trade: Any) -> BrokerOrder:
        st = trade.orderStatus
        oid = str(trade.order.orderId)
        # Una ordre cancel·lada amb execució parcial es registra com a executada per la part feta.
        if st.status == "Filled" or (st.status in ("Cancelled", "ApiCancelled", "Inactive") and st.filled > 0):
            fee = Decimal(0)
            for f in trade.fills:
                cr = f.commissionReport
                c = getattr(cr, "commissionAndFees", None) or getattr(cr, "commission", 0) or 0
                fee += Decimal(str(c))
            when = trade.fills[-1].time if trade.fills else datetime.now(UTC)
            return BrokerOrder(
                oid,
                "filled",
                Fill(Decimal(str(st.filled)), Decimal(str(st.avgFillPrice)), fee, when),
            )
        if st.status in ("Cancelled", "ApiCancelled", "Inactive"):
            return BrokerOrder(oid, "cancelled", message=st.status)
        return BrokerOrder(oid, "pending")

    def order_status(self, broker_order_id: str) -> BrokerOrder:
        def go() -> BrokerOrder:
            ib = self._conn()
            for trade in ib.trades():
                if str(trade.order.orderId) == broker_order_id:
                    return self._to_broker_order(trade)
            return BrokerOrder(broker_order_id, "cancelled", message="Ordre no trobada a IB Gateway")

        return self._run(go)

    def cancel(self, broker_order_id: str) -> None:
        def go() -> None:
            ib = self._conn()
            for trade in ib.openTrades():
                if str(trade.order.orderId) == broker_order_id:
                    ib.cancelOrder(trade.order)

        self._run(go)
