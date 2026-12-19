"""Informe fiscal anual per preparar la declaració a Renta Web (Espanya).

No és assessorament fiscal: és una ajuda per preparar la declaració.
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from inversio.models import Disposal, EquitySnapshot

DISCLAIMER = (
    "Aquest informe és una ajuda automàtica per preparar la declaració i NO constitueix "
    "assessorament fiscal. Verifica les dades amb els certificats dels brokers i, si cal, "
    "consulta un assessor fiscal."
)

# Escala de la base liquidable de l'estalvi (estatal + autonòmica), vigent des de 2025.
SAVINGS_BRACKETS: list[tuple[Decimal | None, Decimal]] = [
    (Decimal(6000), Decimal("0.19")),
    (Decimal(50000), Decimal("0.21")),
    (Decimal(200000), Decimal("0.23")),
    (Decimal(300000), Decimal("0.27")),
    (None, Decimal("0.30")),
]

FOREIGN_ASSETS_THRESHOLD = Decimal(50000)
CARRYFORWARD_YEARS = 4

CENT = Decimal("0.01")


def _eur(x: Decimal) -> str:
    return str(x.quantize(CENT, rounding=ROUND_HALF_UP))


def savings_tax(base: Decimal) -> Decimal:
    if base <= 0:
        return Decimal(0)
    tax = Decimal(0)
    lower = Decimal(0)
    for upper, rate in SAVINGS_BRACKETS:
        top = base if upper is None else min(base, upper)
        if top > lower:
            tax += (top - lower) * rate
        if upper is None or base <= upper:
            break
        lower = upper
    return tax


def _year_bounds(year: int) -> tuple[datetime, datetime]:
    return datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC)


def _disposals(session: Session, year: int) -> list[Disposal]:
    start, end = _year_bounds(year)
    stmt = (
        select(Disposal)
        .where(Disposal.disposed_at >= start, Disposal.disposed_at < end)
        .order_by(Disposal.disposed_at, Disposal.id)
    )
    return list(session.scalars(stmt))


def _year_net(session: Session, year: int) -> Decimal:
    return sum((d.computable_eur for d in _disposals(session, year)), Decimal(0))


def _first_year(session: Session) -> int | None:
    d = session.scalars(select(Disposal).order_by(Disposal.disposed_at).limit(1)).first()
    return d.disposed_at.year if d else None


def _carryforward(session: Session, year: int) -> tuple[Decimal, list[dict[str, str | int]]]:
    """Saldos negatius dels 4 anys anteriors pendents de compensar a l'inici de `year`.

    Simplificació: només es tenen en compte els guanys i pèrdues patrimonials registrats per
    aquest sistema (no altres rendiments de l'estalvi ni operacions d'altres brokers)."""
    first = _first_year(session)
    if first is None or first >= year:
        return Decimal(0), []
    pending: dict[int, Decimal] = {}
    for y in range(first, year):
        net = _year_net(session, y)
        # Les pèrdues caduquen passats 4 anys.
        for py in list(pending):
            if py < y - CARRYFORWARD_YEARS:
                pending.pop(py)
        if net < 0:
            pending[y] = -net
        elif net > 0:
            for py in sorted(pending):
                use = min(pending[py], net)
                pending[py] -= use
                net -= use
                if pending[py] == 0:
                    pending.pop(py)
                if net == 0:
                    break
    pending = {py: v for py, v in pending.items() if py >= year - CARRYFORWARD_YEARS}
    total = sum(pending.values(), Decimal(0))
    return total, [{"year": py, "pending_eur": _eur(v)} for py, v in sorted(pending.items())]


def _section(disposals: list[Disposal]) -> dict[str, Any]:
    gains = sum((d.computable_eur for d in disposals if d.computable_eur > 0), Decimal(0))
    losses = sum((d.computable_eur for d in disposals if d.computable_eur < 0), Decimal(0))
    return {
        "operations": [
            {
                "id": d.id,
                "symbol": d.symbol,
                "kind": d.kind,
                "date": d.disposed_at.date().isoformat(),
                "qty": str(d.qty),
                "transmission_value_eur": _eur(d.proceeds_eur),
                "acquisition_value_eur": _eur(d.cost_eur),
                "gain_eur": _eur(d.gain_eur),
                "blocked_loss_eur": _eur(d.blocked_loss_eur),
                "released_loss_eur": _eur(d.released_loss_eur),
                "computable_eur": _eur(d.computable_eur),
                "wash_warning": d.wash_warning,
                "lots": d.matches,
            }
            for d in disposals
        ],
        "transmission_total_eur": _eur(sum((d.proceeds_eur for d in disposals), Decimal(0))),
        "acquisition_total_eur": _eur(sum((d.cost_eur for d in disposals), Decimal(0))),
        "gains_eur": _eur(gains),
        "losses_eur": _eur(losses),
        "net_eur": _eur(gains + losses),
        "blocked_losses_eur": _eur(sum((d.blocked_loss_eur for d in disposals), Decimal(0))),
    }


def _year_end_values(session: Session, year: int) -> tuple[Decimal, Decimal]:
    _, end = _year_bounds(year)
    snap = session.scalars(
        select(EquitySnapshot).where(EquitySnapshot.taken_at < end).order_by(EquitySnapshot.taken_at.desc()).limit(1)
    ).first()
    if snap is None or snap.taken_at.year != year:
        return Decimal(0), Decimal(0)
    return snap.stock_value_eur + snap.cash_eur, snap.crypto_value_eur


def build_annual_report(session: Session, year: int) -> dict[str, Any]:
    disposals = _disposals(session, year)
    stocks = [d for d in disposals if d.asset_class in ("stock", "etf")]
    crypto = [d for d in disposals if d.asset_class == "crypto"]

    net_year = sum((d.computable_eur for d in disposals), Decimal(0))
    pending, pending_detail = _carryforward(session, year)
    compensated = min(pending, net_year) if net_year > 0 else Decimal(0)
    base = net_year - compensated if net_year > 0 else Decimal(0)
    tax = savings_tax(base)

    stock_value, crypto_value = _year_end_values(session, year)
    warnings: list[str] = []
    if any(d.blocked_loss_eur > 0 for d in stocks):
        warnings.append(
            "Hi ha pèrdues bloquejades per la regla dels dos mesos (art. 33.5.f LIRPF): "
            "s'integraran quan es transmetin els valors recomprats."
        )
    if any(d.wash_warning for d in crypto):
        warnings.append(
            "Hi ha vendes de cripto amb pèrdues i recompres properes. Hisenda no ha fixat un criteri "
            "clar sobre si s'hi aplica la regla dels dos mesos: revisa-ho amb un assessor."
        )
    if stock_value > FOREIGN_ASSETS_THRESHOLD:
        warnings.append(
            f"Valors i comptes a l'estranger ({_eur(stock_value)} €) superen 50.000 € a 31/12: "
            "pot caldre presentar el model 720 (abans del 31 de març)."
        )
    if crypto_value > FOREIGN_ASSETS_THRESHOLD:
        warnings.append(
            f"Monedes virtuals a l'estranger ({_eur(crypto_value)} €) superen 50.000 € a 31/12: "
            "pot caldre presentar el model 721 (abans del 31 de març)."
        )

    return {
        "year": year,
        "disclaimer": DISCLAIMER,
        "stocks": {
            "renta_web_section": (
                "Ganancias y pérdidas patrimoniales derivadas de transmisiones de acciones "
                "admitidas a negociación (incl. ETF)"
            ),
            **_section(stocks),
        },
        "crypto": {
            "renta_web_section": "Ganancias y pérdidas patrimoniales derivadas de transmisiones de monedas virtuales",
            **_section(crypto),
        },
        "summary": {
            "net_gains_losses_eur": _eur(net_year),
            "pending_losses_previous_years_eur": _eur(pending),
            "pending_losses_detail": pending_detail,
            "compensated_eur": _eur(compensated),
            "savings_base_estimate_eur": _eur(base),
            "tax_estimate_eur": _eur(tax),
            "losses_to_carry_forward_eur": _eur(-net_year if net_year < 0 else Decimal(0)),
            "brackets": [
                {"up_to_eur": str(u) if u is not None else None, "rate_pct": str(r * 100)}
                for u, r in SAVINGS_BRACKETS
            ],
            "notes": [
                "L'estimació només inclou les operacions d'aquest sistema; no inclou dividends, "
                "interessos ni altres rendiments de l'estalvi.",
                "Les pèrdues netes es poden compensar amb guanys dels 4 anys següents. També es poden "
                "compensar amb fins al 25 % del saldo positiu de rendiments del capital mobiliari.",
            ],
        },
        "foreign_assets": {
            "stock_broker_value_eur": _eur(stock_value),
            "crypto_value_eur": _eur(crypto_value),
            "threshold_eur": _eur(FOREIGN_ASSETS_THRESHOLD),
            "model_720_alert": stock_value > FOREIGN_ASSETS_THRESHOLD,
            "model_721_alert": crypto_value > FOREIGN_ASSETS_THRESHOLD,
        },
        "warnings": warnings,
        "filing_guide": [
            "Renta Web → Ganancias y pérdidas patrimoniales → apartat d'accions admitides a negociació: "
            "una entrada per valor amb valor de transmissió i d'adquisició (comissions incloses).",
            "Renta Web → apartat de monedes virtuals: una entrada per moneda amb els mateixos imports.",
            "Revisa que les dades fiscals (datos fiscales) de l'AEAT coincideixin amb aquest informe; "
            "els brokers estrangers no sempre hi apareixen.",
            "Les pèrdues bloquejades no s'inclouen aquest any: es declaren quan es venguin els valors recomprats.",
        ],
    }
