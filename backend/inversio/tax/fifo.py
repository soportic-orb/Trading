"""Lots fiscals i càlcul de guanys i pèrdues pel mètode FIFO (normativa espanyola).

- Cada compra (o adquisició per permuta) crea un lot amb el seu cost en euros, comissions incloses.
- Cada venda (o permuta de cripto) consumeix lots per ordre d'antiguitat (FIFO).
- Regla dels dos mesos (art. 33.5.f LIRPF) per a valors cotitzats (accions i ETF): si hi ha
  adquisició de valors homogenis en els 2 mesos anteriors o posteriors a una venda amb pèrdues,
  la pèrdua corresponent queda diferida i s'assigna als lots recomprats; s'allibera quan
  aquests lots es transmeten. Per a cripto només es genera un avís.
"""

from datetime import datetime
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from inversio.models import Disposal, Lot

TWO_MONTHS = relativedelta(months=2)
ZERO = Decimal(0)


def is_listed_security(asset_class: str) -> bool:
    return asset_class in ("stock", "etf")


class InsufficientLotsError(ValueError):
    pass


def _open_lots(session: Session, symbol: str) -> list[Lot]:
    stmt = (
        select(Lot)
        .where(Lot.symbol == symbol, Lot.remaining_qty > 0)
        .order_by(Lot.acquired_at, Lot.id)
    )
    return list(session.scalars(stmt))


def _available_as_replacement(lot: Lot) -> Decimal:
    return max(min(lot.remaining_qty, lot.qty - lot.replacement_qty_used), ZERO)


def record_acquisition(
    session: Session,
    *,
    symbol: str,
    asset_class: str,
    at: datetime,
    qty: Decimal,
    cost_eur: Decimal,
    order_id: int | None = None,
) -> Lot:
    """Registra una compra. Aplica la regla dels 2 mesos cap enrere (vendes amb pèrdua prèvies)."""
    if qty <= 0:
        raise ValueError("La quantitat ha de ser positiva")
    lot = Lot(
        symbol=symbol,
        asset_class=asset_class,
        acquired_at=at,
        qty=qty,
        remaining_qty=qty,
        cost_eur=cost_eur,
        replacement_qty_used=ZERO,
        deferred_loss_eur=ZERO,
        order_id=order_id,
    )
    session.add(lot)
    session.flush()

    # Vendes amb pèrdues dels 2 mesos anteriors que aquesta compra converteix en recompra.
    stmt = (
        select(Disposal)
        .where(
            Disposal.symbol == symbol,
            Disposal.disposed_at >= at - TWO_MONTHS,
            Disposal.disposed_at <= at,
            Disposal.gain_eur < 0,
        )
        .order_by(Disposal.disposed_at, Disposal.id)
    )
    for d in session.scalars(stmt):
        if not is_listed_security(asset_class):
            d.wash_warning = True
            continue
        unblocked = d.qty - d.blocked_qty
        avail = _available_as_replacement(lot)
        block_qty = min(unblocked, avail)
        if block_qty <= 0:
            continue
        loss_per_unit = -d.gain_eur / d.qty
        amount = loss_per_unit * block_qty
        d.blocked_qty += block_qty
        d.blocked_loss_eur += amount
        lot.replacement_qty_used += block_qty
        lot.deferred_loss_eur += amount
    session.flush()
    return lot


def record_disposal(
    session: Session,
    *,
    symbol: str,
    asset_class: str,
    at: datetime,
    qty: Decimal,
    proceeds_eur: Decimal,
    order_id: int | None = None,
    kind: str = "sale",
) -> Disposal:
    """Registra una venda o permuta. `proceeds_eur` és el valor de transmissió net de comissions."""
    if qty <= 0:
        raise ValueError("La quantitat ha de ser positiva")
    lots = _open_lots(session, symbol)
    if sum((lot.remaining_qty for lot in lots), ZERO) < qty:
        raise InsufficientLotsError(f"No hi ha prou lots de {symbol} per vendre {qty}")

    remaining = qty
    cost = ZERO
    released = ZERO
    matches: list[dict[str, str | int]] = []
    consumed_ids: set[int] = set()
    for lot in lots:
        if remaining <= 0:
            break
        take = min(lot.remaining_qty, remaining)
        frac = take / lot.remaining_qty
        lot_cost = lot.cost_eur * take / lot.qty
        lot_release = lot.deferred_loss_eur * frac
        lot.remaining_qty -= take
        lot.deferred_loss_eur -= lot_release
        cost += lot_cost
        released += lot_release
        remaining -= take
        consumed_ids.add(lot.id)
        matches.append(
            {
                "lot_id": lot.id,
                "acquired_at": lot.acquired_at.isoformat(),
                "qty": str(take),
                "cost_eur": str(lot_cost),
            }
        )

    gain = proceeds_eur - cost
    disposal = Disposal(
        symbol=symbol,
        asset_class=asset_class,
        kind=kind,
        disposed_at=at,
        qty=qty,
        proceeds_eur=proceeds_eur,
        cost_eur=cost,
        gain_eur=gain,
        blocked_loss_eur=ZERO,
        blocked_qty=ZERO,
        released_loss_eur=released,
        wash_warning=False,
        matches=matches,
        order_id=order_id,
    )
    session.add(disposal)
    session.flush()

    if gain < 0:
        # Recompres en els 2 mesos anteriors que continuen en cartera.
        stmt = (
            select(Lot)
            .where(
                Lot.symbol == symbol,
                Lot.acquired_at >= at - TWO_MONTHS,
                Lot.acquired_at <= at,
                Lot.remaining_qty > 0,
            )
            .order_by(Lot.acquired_at, Lot.id)
        )
        loss_per_unit = -gain / qty
        for lot in session.scalars(stmt):
            if not is_listed_security(asset_class):
                disposal.wash_warning = True
                break
            avail = _available_as_replacement(lot)
            block_qty = min(qty - disposal.blocked_qty, avail)
            if block_qty <= 0:
                continue
            amount = loss_per_unit * block_qty
            disposal.blocked_qty += block_qty
            disposal.blocked_loss_eur += amount
            lot.replacement_qty_used += block_qty
            lot.deferred_loss_eur += amount
            if disposal.blocked_qty >= qty:
                break
    session.flush()
    return disposal


def record_crypto_swap(
    session: Session,
    *,
    sold_symbol: str,
    sold_qty: Decimal,
    bought_symbol: str,
    bought_qty: Decimal,
    value_eur: Decimal,
    fee_eur: Decimal,
    at: datetime,
    order_id: int | None = None,
) -> tuple[Disposal, Lot]:
    """Permuta entre criptomonedes: és una transmissió (valor de mercat en euros) i una adquisició."""
    disposal = record_disposal(
        session,
        symbol=sold_symbol,
        asset_class="crypto",
        at=at,
        qty=sold_qty,
        proceeds_eur=value_eur - fee_eur,
        order_id=order_id,
        kind="swap",
    )
    lot = record_acquisition(
        session,
        symbol=bought_symbol,
        asset_class="crypto",
        at=at,
        qty=bought_qty,
        cost_eur=value_eur,
        order_id=order_id,
    )
    return disposal, lot


def has_recent_realized_loss(session: Session, symbol: str, at: datetime) -> bool:
    """Hi ha alguna venda amb pèrdues d'aquest valor en els 2 mesos anteriors?"""
    stmt = select(Disposal.id).where(
        Disposal.symbol == symbol,
        Disposal.gain_eur < 0,
        Disposal.disposed_at >= at - TWO_MONTHS,
        Disposal.disposed_at <= at,
    )
    return session.scalars(stmt).first() is not None
