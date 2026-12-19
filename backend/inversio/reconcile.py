"""Conciliació diària de la cartera interna amb els comptes reals d'IBKR i Kraken.

Codi determinista (cap IA). Compara, per a cada broker real:
- les posicions del bot amb les del compte (el compte pot tenir posicions de l'usuari alienes al bot);
- l'efectiu que el bot creu tenir amb l'efectiu real (en euros);
- que cap moneda tingui saldo negatiu (seria un préstec o marge).

Si hi ha una discrepància perillosa ("mismatch"), el bot es posa en pausa: no fa cap compra nova,
però els stop-loss continuen actius. Cal revisar-ho i reprendre'l des de l'app.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from inversio.brokers.base import BrokerAccount, ReconcilableBroker
from inversio.engine import Engine
from inversio.models import CashAccount, Position, Reconciliation

log = logging.getLogger(__name__)

# Tolerància de l'efectiu: comissions arrodonides, interessos, canvi de divisa del dia.
CASH_TOLERANCE_EUR = Decimal("5")
CASH_TOLERANCE_PCT = Decimal("0.01")
# Tolerància relativa de quantitat per a cripto (comissions cobrades en l'actiu base).
CRYPTO_QTY_TOLERANCE = Decimal("0.005")


@dataclass
class Issue:
    severity: str  # warning | mismatch
    kind: str
    message: str
    symbol: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"severity": self.severity, "kind": self.kind, "message": self.message, "symbol": self.symbol}


def _fmt(x: Decimal) -> str:
    """Quantitat sense zeros sobrants (2.0000000000 → 2)."""
    return format(x.normalize(), "f")


def _broker_qty(account: BrokerAccount, symbol: str, asset_class: str) -> Decimal:
    if symbol in account.positions:
        return account.positions[symbol]
    if asset_class == "crypto" and "/" in symbol:
        return account.positions.get(symbol.split("/")[0], Decimal(0))
    return Decimal(0)


def compare(
    account: BrokerAccount,
    positions: list[Position],
    bot_cash_eur: Decimal,
    eur_per_unit: Any,
) -> list[Issue]:
    """Compara el compte real amb el llibre intern d'un broker. Funció pura (testejable)."""
    issues: list[Issue] = []
    for p in positions:
        real = _broker_qty(account, p.symbol, p.asset_class)
        tol = p.qty * CRYPTO_QTY_TOLERANCE if p.asset_class == "crypto" else Decimal(0)
        if real < p.qty - tol:
            issues.append(Issue(
                "mismatch", "position_missing",
                f"{p.symbol}: el bot té {_fmt(p.qty)} però al compte n'hi ha {_fmt(real)}.", p.symbol,
            ))
        elif real > p.qty + tol:
            issues.append(Issue(
                "warning", "position_extra",
                f"{p.symbol}: al compte n'hi ha {_fmt(real)} i el bot en gestiona {_fmt(p.qty)} "
                "(la resta pot ser teva i el bot no la tocarà).", p.symbol,
            ))

    real_cash = Decimal(0)
    for ccy, amount in account.cash.items():
        if amount < 0:
            issues.append(Issue(
                "mismatch", "negative_cash",
                f"Saldo negatiu en {ccy} ({_fmt(amount)}): seria un préstec o marge. Revisa el compte.",
            ))
        real_cash += amount * eur_per_unit(ccy)
    # El compte pot tenir més efectiu (de l'usuari); el problema és que en tingui menys que el bot.
    tolerance = max(CASH_TOLERANCE_EUR, bot_cash_eur * CASH_TOLERANCE_PCT)
    if real_cash + tolerance < bot_cash_eur:
        issues.append(Issue(
            "mismatch", "cash_short",
            f"El bot creu tenir {bot_cash_eur.quantize(Decimal('0.01'))} € d'efectiu però al compte només hi ha "
            f"{real_cash.quantize(Decimal('0.01'))} €.",
        ))
    return issues


def reconcile(engine: Engine) -> list[Reconciliation]:
    """Concilia tots els brokers reals. Retorna els registres creats."""
    results: list[Reconciliation] = []
    engine.sync_orders()
    for broker in engine.brokers.values():
        if not isinstance(broker, ReconcilableBroker):
            continue  # broker simulat: no hi ha compte real
        rec = Reconciliation(broker=broker.name, created_at=engine.clock())
        try:
            account = broker.account_snapshot()
        except Exception as exc:
            log.warning("No s'ha pogut obtenir el compte de %s: %s", broker.name, exc)
            rec.status = "error"
            rec.issues = [{"severity": "error", "kind": "unavailable", "message": f"Broker no disponible: {exc}",
                           "symbol": None}]
            engine.notifier.notify(f"Conciliació fallida: {broker.name}", str(exc)[:200], {"type": "reconcile"})
        else:
            with engine._lock, engine.sf.begin() as s:
                positions = list(s.scalars(select(Position).where(Position.broker == broker.name)))
                cash_row = s.get(CashAccount, broker.name)
                bot_cash = cash_row.cash_eur if cash_row else Decimal(0)
                issues = compare(account, positions, bot_cash, engine.market.eur_per_unit)
                rec.issues = [i.as_dict() for i in issues]
                rec.snapshot = {
                    "cash": {k: _fmt(v) for k, v in account.cash.items()},
                    "positions": {k: _fmt(v) for k, v in account.positions.items()},
                    "bot_cash_eur": str(bot_cash.quantize(Decimal("0.01"))),
                    "bot_positions": {p.symbol: _fmt(p.qty) for p in positions},
                }
                severities = {i.severity for i in issues}
                rec.status = "mismatch" if "mismatch" in severities else "warning" if severities else "ok"
                if rec.status == "mismatch":
                    st = engine.state(s)
                    if st.status == "running":
                        st.status = "paused"
                        st.reason = f"Conciliació: discrepàncies a {broker.name}. Revisa-les abans de reprendre."
                    engine.notifier.notify(
                        f"Discrepància a {broker.name}",
                        "; ".join(i.message for i in issues if i.severity == "mismatch")[:300],
                        {"type": "reconcile"},
                    )
        with engine.sf.begin() as s:
            s.add(rec)
            s.flush()
            s.expunge(rec)
        results.append(rec)
    return results
