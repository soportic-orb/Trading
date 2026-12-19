"""Mòdul de risc: codi determinista (cap IA) que té l'última paraula sobre cada ordre.

Cap decisió de l'agent arriba al broker sense passar per `RiskManager.evaluate`.
"""

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from pydantic import BaseModel, Field

AssetClass = Literal["stock", "etf", "crypto"]


class RiskLimits(BaseModel):
    """Límits de risc. Els valors per defecte són els de la Fase 1."""

    max_position_pct: float = Field(10.0, gt=0, le=100, description="Màx. % del patrimoni per actiu")
    max_crypto_pct: float = Field(30.0, ge=0, le=100, description="Màx. % del patrimoni en cripto")
    default_stop_loss_pct: float = Field(5.0, gt=0, le=50)
    max_stop_loss_pct: float = Field(10.0, gt=0, le=50)
    max_daily_loss_pct: float = Field(2.0, gt=0, le=100, description="Bloqueja compres")
    max_drawdown_pct: float = Field(10.0, gt=0, le=100, description="Atura el bot i avisa")
    max_trades_per_day: int = Field(5, ge=0, le=100)
    min_confidence: float = Field(0.6, ge=0, le=1)
    min_order_eur: float = Field(50.0, ge=0)
    avoid_wash_sale: bool = True


# Direcció en què un límit és "més estricte": +1 si un valor més alt és més estricte, -1 si és més baix.
_STRICTER_DIRECTION: dict[str, int] = {
    "max_position_pct": -1,
    "max_crypto_pct": -1,
    "default_stop_loss_pct": -1,
    "max_stop_loss_pct": -1,
    "max_daily_loss_pct": -1,
    "max_drawdown_pct": -1,
    "max_trades_per_day": -1,
    "min_confidence": +1,
    "min_order_eur": +1,
    "avoid_wash_sale": +1,
}


def loosened_fields(old: RiskLimits, new: RiskLimits) -> list[str]:
    """Llista els camps on `new` és més permissiu que `old` (afluixar demana confirmació)."""
    out: list[str] = []
    for name, direction in _STRICTER_DIRECTION.items():
        a, b = getattr(old, name), getattr(new, name)
        if a == b:
            continue
        if (b > a and direction < 0) or (b < a and direction > 0):
            out.append(name)
    return out


@dataclass
class PortfolioView:
    """Fotografia de la cartera que necessita el mòdul de risc (tot en euros)."""

    equity_eur: Decimal
    cash_eur: Decimal  # efectiu disponible al compte del broker que executarà l'ordre
    position_values_eur: dict[str, Decimal]  # símbol -> valor actual
    position_qty: dict[str, Decimal]  # símbol -> quantitat
    crypto_value_eur: Decimal
    day_start_equity_eur: Decimal
    peak_equity_eur: Decimal
    trades_today: int


@dataclass
class Proposal:
    """Proposta de l'agent decisor."""

    symbol: str
    asset_class: AssetClass
    action: Literal["buy", "sell", "hold"]
    confidence: float
    size_pct: float  # % del patrimoni que l'agent voldria tenir en aquest actiu
    stop_loss_pct: float | None
    target_pct: float | None
    price: Decimal  # últim preu en moneda local
    eur_per_unit: Decimal  # euros per unitat de moneda local
    lot_step: Decimal = Decimal("1")  # mínim increment de quantitat (1 acció; 0.00000001 cripto)


@dataclass
class Verdict:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    side: Literal["buy", "sell"] | None = None
    qty: Decimal = Decimal(0)
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    target_price: Decimal | None = None
    halt_bot: bool = False  # el drawdown ha superat el límit


def drawdown_pct(view: PortfolioView) -> float:
    if view.peak_equity_eur <= 0:
        return 0.0
    dd = (view.peak_equity_eur - view.equity_eur) / view.peak_equity_eur * 100
    return float(max(dd, Decimal(0)))


def daily_pnl_pct(view: PortfolioView) -> float:
    if view.day_start_equity_eur <= 0:
        return 0.0
    return float((view.equity_eur - view.day_start_equity_eur) / view.day_start_equity_eur * 100)


def _round_down(qty: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return qty
    return (qty / step).to_integral_value(rounding=ROUND_DOWN) * step


class RiskManager:
    def __init__(
        self,
        limits: RiskLimits,
        slippage: Decimal = Decimal("0.002"),
        max_order_eur: Decimal | None = None,
    ):
        self.limits = limits
        self.slippage = slippage
        # Mode live: import màxim d'una compra (configuració del servidor, no editable des de l'app).
        self.max_order_eur = max_order_eur

    def evaluate(
        self,
        p: Proposal,
        view: PortfolioView,
        *,
        recent_realized_loss: bool = False,
    ) -> Verdict:
        """Valida una proposta. `recent_realized_loss`: hi ha una venda amb pèrdua d'aquest valor
        en els darrers 2 mesos (una recompra la bloquejaria fiscalment)."""
        L = self.limits
        reasons: list[str] = []

        dd = drawdown_pct(view)
        if dd >= L.max_drawdown_pct:
            return Verdict(
                False,
                [f"Drawdown del {dd:.2f} % ≥ {L.max_drawdown_pct} %: s'atura el bot."],
                halt_bot=True,
            )

        if p.action == "hold":
            return Verdict(False, ["L'agent proposa mantenir: no hi ha ordre."])

        if p.price <= 0 or p.eur_per_unit <= 0:
            return Verdict(False, ["Preu no vàlid."])

        if p.confidence < L.min_confidence:
            return Verdict(False, [f"Confiança {p.confidence:.2f} < mínim {L.min_confidence:.2f}."])

        if view.trades_today >= L.max_trades_per_day:
            return Verdict(False, [f"Ja s'han fet {view.trades_today} operacions avui (màx. {L.max_trades_per_day})."])

        if p.action == "sell":
            held = view.position_qty.get(p.symbol, Decimal(0))
            if held <= 0:
                return Verdict(False, ["No hi ha posició per vendre (les vendes en curt estan prohibides)."])
            limit = (p.price * (1 - self.slippage)).quantize(Decimal("0.0001"))
            return Verdict(True, ["Venda de tota la posició."], side="sell", qty=held, limit_price=limit)

        # --- Compres ---
        dpnl = daily_pnl_pct(view)
        if dpnl <= -L.max_daily_loss_pct:
            return Verdict(False, [f"Pèrdua diària del {dpnl:.2f} %: compres bloquejades (màx. {L.max_daily_loss_pct} %)."])

        if L.avoid_wash_sale and recent_realized_loss and p.asset_class in ("stock", "etf"):
            return Verdict(
                False,
                ["Recompra en menys de 2 mesos d'una venda amb pèrdues: bloquejaria la pèrdua fiscal (art. 33.5.f LIRPF)."],
            )

        stop_pct = p.stop_loss_pct if p.stop_loss_pct and p.stop_loss_pct > 0 else L.default_stop_loss_pct
        if stop_pct > L.max_stop_loss_pct:
            reasons.append(f"Stop-loss reduït del {stop_pct} % al màxim {L.max_stop_loss_pct} %.")
            stop_pct = L.max_stop_loss_pct

        equity = view.equity_eur
        size_pct = min(max(p.size_pct, 0.0), L.max_position_pct)
        if p.size_pct > L.max_position_pct:
            reasons.append(f"Mida reduïda al {L.max_position_pct} % per actiu.")
        current = view.position_values_eur.get(p.symbol, Decimal(0))
        budget = equity * Decimal(str(size_pct)) / 100 - current

        if p.asset_class == "crypto":
            crypto_room = equity * Decimal(str(L.max_crypto_pct)) / 100 - view.crypto_value_eur
            if crypto_room < budget:
                reasons.append(f"Limitat pel màxim del {L.max_crypto_pct} % en cripto.")
                budget = crypto_room

        if budget > view.cash_eur:
            reasons.append("Limitat per l'efectiu disponible (sense palanquejament).")
            budget = view.cash_eur

        if self.max_order_eur is not None and budget > self.max_order_eur:
            reasons.append(f"Limitat a {self.max_order_eur} € per ordre (mode live).")
            budget = self.max_order_eur

        limit = (p.price * (1 + self.slippage)).quantize(Decimal("0.0001"))
        unit_eur = limit * p.eur_per_unit
        # Reserva per a comissions.
        qty = _round_down(budget * Decimal("0.995") / unit_eur, p.lot_step) if unit_eur > 0 else Decimal(0)
        notional = qty * unit_eur
        if qty <= 0 or notional < Decimal(str(L.min_order_eur)):
            return Verdict(False, reasons + [f"Import {notional:.2f} € inferior al mínim de {L.min_order_eur:.0f} €."])

        stop_price = (p.price * (1 - Decimal(str(stop_pct)) / 100)).quantize(Decimal("0.0001"))
        target_price = None
        if p.target_pct and p.target_pct > 0:
            target_price = (p.price * (1 + Decimal(str(p.target_pct)) / 100)).quantize(Decimal("0.0001"))

        return Verdict(
            True,
            reasons + [f"Compra de {qty} a {limit} (stop {stop_price}, {stop_pct} %)."],
            side="buy",
            qty=qty,
            limit_price=limit,
            stop_price=stop_price,
            target_price=target_price,
        )
