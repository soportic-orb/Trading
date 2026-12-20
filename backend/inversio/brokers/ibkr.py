"""Interactive Brokers (accions i ETF) amb `ib_async` contra IB Gateway.

En paper, IB Gateway ha d'estar connectat a un compte paper ("DU..."); en live, al compte real
indicat a IB_ACCOUNT. `ib_async` necessita un bucle asyncio propi, així que totes les crides
passen per un fil dedicat.
"""

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, TypeVar

from inversio.brokers.base import BrokerAccount, BrokerOrder, Fill, Side, validate_order

log = logging.getLogger(__name__)
R = TypeVar("R")

# Variació mínima de preu de les accions dels EUA per sobre d'1 $.
PRICE_TICK = Decimal("0.01")


def _init_loop() -> None:
    asyncio.set_event_loop(asyncio.new_event_loop())


def check_accounts(accounts: list[str], *, live: bool, account: str | None) -> None:
    """Comprova que IB Gateway està connectat al tipus de compte esperat. Llança RuntimeError si no."""
    if not accounts:
        raise RuntimeError("IB Gateway no informa de cap compte: operació bloquejada.")
    paper = [a.startswith("DU") for a in accounts]
    if not live and not all(paper):
        raise RuntimeError("IB Gateway no està connectat a un compte paper: operació bloquejada.")
    if live:
        if any(paper):
            raise RuntimeError("Mode live però IB Gateway està connectat a un compte paper: operació bloquejada.")
        if not account or account not in accounts:
            raise RuntimeError(f"El compte {account!r} no és entre els comptes d'IB Gateway: operació bloquejada.")


def round_to_tick(price: Decimal, tick: Decimal = PRICE_TICK) -> Decimal:
    return (price / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick


class IBKRBroker:
    def __init__(self, host: str, port: int, client_id: int, *, live: bool = False, account: str | None = None):
        self.host, self.port, self.client_id = host, port, client_id
        self.live = live
        self.account = account or None
        # Els noms separen els llibres interns de paper i live (vegeu Engine.initialize).
        self.name = "ibkr-live" if live else "ibkr"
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
            try:
                check_accounts(list(self._ib.managedAccounts()), live=self.live, account=self.account)
            except RuntimeError:
                self._ib.disconnect()
                raise
        return self._ib

    def lot_step(self, symbol: str, asset_class: str) -> Decimal:
        return Decimal(1)

    def place_limit_order(
        self, *, symbol: str, asset_class: str, side: Side, qty: Decimal, limit_price: Decimal, currency: str
    ) -> BrokerOrder:
        validate_order(side, qty, limit_price)
        price = round_to_tick(limit_price)
        validate_order(side, qty, price)

        def go() -> BrokerOrder:
            from ib_async import LimitOrder, Stock

            ib = self._conn()
            contract = Stock(symbol, "SMART", currency)
            ib.qualifyContracts(contract)
            order = LimitOrder(side.upper(), float(qty), float(price), tif="DAY", outsideRth=False)
            if self.account:
                order.account = self.account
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

    def account_snapshot(self) -> BrokerAccount:
        def go() -> BrokerAccount:
            ib = self._conn()
            acct = self.account or ""
            cash: dict[str, Decimal] = {}
            for v in ib.accountValues(acct):
                if v.tag == "CashBalance" and v.currency not in ("BASE", "") and (not acct or v.account == acct):
                    cash[v.currency] = cash.get(v.currency, Decimal(0)) + Decimal(str(v.value))
            positions: dict[str, Decimal] = {}
            for p in ib.positions(acct):
                if p.contract.secType == "STK":
                    sym = p.contract.symbol
                    positions[sym] = positions.get(sym, Decimal(0)) + Decimal(str(p.position))
            return BrokerAccount(cash=cash, positions=positions)

        return self._run(go)
