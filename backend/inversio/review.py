"""Autoavaluació setmanal de l'agent amb propostes de canvi que l'usuari aprova des de l'app.

Claude revisa les decisions, les operacions i el rendiment de la setmana i proposa canvis. Les
propostes es validen amb codi determinista i MAI s'apliquen soles: cal aprovar-les a l'app, i
afluixar un límit de risc demana `confirm: true` (Face ID). Només es poden proposar:
- canvis de límits de risc (no es pot desactivar la protecció fiscal de recompres);
- canvis de l'univers d'actius;
- lliçons: criteris breus que el decisor veurà a partir d'aleshores.
"""

import logging
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from inversio.agents.llm import LLM, LLMUnavailable
from inversio.agents.pipeline import DATA_RULE, STYLE, wrap_data
from inversio.agents.schemas import ProposedChange, WeeklyReviewOutput
from inversio.engine import Engine
from inversio.models import (
    ChangeProposal,
    Decision,
    Disposal,
    EquitySnapshot,
    Order,
    Position,
    UniverseAsset,
    WeeklyReview,
)
from inversio.risk import RiskLimits, loosened_fields

log = logging.getLogger(__name__)

MAX_PROPOSALS = 5
LESSON_MAX_CHARS = 300
# La protecció de la regla dels dos mesos no es pot desactivar des d'una proposta de l'agent.
PROPOSABLE_LIMITS = tuple(f for f in RiskLimits.model_fields if f != "avoid_wash_sale")
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}(/[A-Z]{2,5})?$")

REVIEW_SYSTEM = f"""Ets l'auditor d'un sistema d'inversió personal de swing trading (resident a
Espanya, horitzó de dies a setmanes, mai intradia, palanquejament, derivats ni vendes en curt).
Cada setmana revises honestament què ha fet l'agent decisor: decisions, operacions, rebuigs del
mòdul de risc i rendiment comparat amb l'S&P 500.

Pots proposar, com a màxim, {MAX_PROPOSALS} canvis, que l'usuari aprovarà o rebutjarà:
- kind "risk_limit": canviar un límit (field = un de {", ".join(PROPOSABLE_LIMITS)}; new_value = nou valor).
- kind "universe": afegir, activar o desactivar un actiu (symbol, asset_class, enabled).
- kind "lesson": un criteri breu i general que el decisor tindrà en compte (text).
Omple només els camps del tipus triat i deixa els altres a null.

Regles:
- Prioritza preservar el capital. Amb poques operacions, la mostra és petita: digues-ho i sigues prudent.
- Proposa canvis només si les dades els justifiquen; zero propostes és una resposta vàlida.
- Mai proposis res per operar amb més risc només perquè el mercat ha pujat.
{DATA_RULE} {STYLE}"""


class NeedsConfirmation(Exception):
    def __init__(self, loosened: list[str]):
        super().__init__("Afluixar límits requereix confirmació")
        self.loosened = loosened


def _pct(a: Decimal | None, b: Decimal | None) -> float | None:
    if a is None or b is None or a == 0:
        return None
    return round(float((b / a - 1) * 100), 2)


def gather_stats(engine: Engine, start: datetime, end: datetime) -> dict[str, Any]:
    """Dades objectives del període (sense IA)."""
    with engine.sf() as s:
        decisions = list(s.scalars(
            select(Decision).where(Decision.created_at >= start, Decision.created_at < end).order_by(Decision.id)
        ))
        actions = Counter(d.action for d in decisions)
        rejections = Counter(
            d.risk_reasons[0] for d in decisions
            if d.action in ("buy", "sell") and not d.risk_approved and d.risk_reasons
        )
        filled = list(s.scalars(
            select(Order).where(Order.filled_at >= start, Order.filled_at < end, Order.status == "filled")
        ))
        disposals = list(s.scalars(
            select(Disposal).where(Disposal.disposed_at >= start, Disposal.disposed_at < end)
        ))
        first = s.scalars(select(EquitySnapshot).where(EquitySnapshot.taken_at >= start)
                          .order_by(EquitySnapshot.taken_at).limit(1)).first()
        last = s.scalars(select(EquitySnapshot).where(EquitySnapshot.taken_at < end)
                         .order_by(EquitySnapshot.taken_at.desc()).limit(1)).first()
        positions = [
            {"simbol": p.symbol, "cost_eur": str(p.cost_eur.quantize(Decimal("0.01"))),
             "valor_eur": str(engine.position_value_eur(p).quantize(Decimal("0.01"))),
             "obert_el": p.opened_at.date().isoformat()}
            for p in s.scalars(select(Position))
        ]
        limits = engine.limits(s).model_dump()
        universe = [
            {"simbol": a.symbol, "classe": a.asset_class, "actiu": a.enabled}
            for a in s.scalars(select(UniverseAsset))
        ]
        sample = [
            {"simbol": d.symbol, "accio": d.action, "confianca": d.confidence, "aprovada": d.risk_approved,
             "motiu_risc": d.risk_reasons[0] if d.risk_reasons else None,
             "raonament": (d.rationale or d.error or "")[:300]}
            for d in decisions[-25:]
        ]

    bench = None
    try:
        bars = [b for b in engine.market.history("SPY", "etf", days=30)
                if start.date() <= b.day <= end.date()]
        if len(bars) >= 2:
            bench = round((bars[-1].close / bars[0].close - 1) * 100, 2)
    except Exception as exc:
        log.warning("Sense dades de l'S&P 500 per a l'autoavaluació: %s", exc)

    gains = [d.gain_eur for d in disposals]
    return {
        "periode": {"inici": start.date().isoformat(), "final": end.date().isoformat()},
        "decisions": {"total": len(decisions), "per_accio": dict(actions),
                      "aprovades": sum(1 for d in decisions if d.risk_approved),
                      "sense_resposta_del_model": actions.get("none", 0)},
        "rebuigs_del_risc_mes_frequents": rejections.most_common(5),
        "operacions_executades": {"total": len(filled),
                                  "per_origen": dict(Counter(o.source for o in filled))},
        "vendes": {"total": len(disposals),
                   "guanyadores": sum(1 for g in gains if g > 0),
                   "resultat_eur": str(sum(gains, Decimal(0)).quantize(Decimal("0.01")))},
        "patrimoni": {"inici_eur": str(first.equity_eur.quantize(Decimal("0.01"))) if first else None,
                      "final_eur": str(last.equity_eur.quantize(Decimal("0.01"))) if last else None,
                      "rendiment_pct": _pct(first.equity_eur if first else None, last.equity_eur if last else None)},
        "sp500_rendiment_pct": bench,
        "posicions_obertes": positions,
        "limits_de_risc": limits,
        "univers": universe,
        "mostra_de_decisions": sample,
    }


def validate_change(c: ProposedChange, limits: RiskLimits) -> tuple[str, str | None, dict[str, Any]]:
    """Valida una proposta. Retorna (estat, nota, payload): estat pending o invalid."""
    if c.kind == "risk_limit":
        if c.field not in PROPOSABLE_LIMITS:
            return "invalid", f"Límit no permès: {c.field}", {"field": c.field, "new_value": c.new_value}
        if c.new_value is None:
            return "invalid", "Falta el nou valor", {"field": c.field}
        old = getattr(limits, c.field)
        value: float | int = int(c.new_value) if isinstance(old, int) else float(c.new_value)
        payload = {"field": c.field, "old_value": old, "new_value": value}
        try:
            new = RiskLimits(**(limits.model_dump() | {c.field: value}))
        except ValidationError as exc:
            return "invalid", f"Valor fora de rang: {exc.errors()[0]['msg']}", payload
        if new.default_stop_loss_pct > new.max_stop_loss_pct:
            return "invalid", "El stop-loss per defecte no pot superar el màxim", payload
        if new == limits:
            return "invalid", "No canvia res", payload
        payload["loosens"] = bool(loosened_fields(limits, new))
        return "pending", None, payload
    if c.kind == "universe":
        sym = (c.symbol or "").strip().upper()
        payload = {"symbol": sym, "asset_class": c.asset_class, "enabled": c.enabled is not False}
        if not _SYMBOL.match(sym) or c.asset_class is None:
            return "invalid", "Símbol o classe d'actiu no vàlids", payload
        if (c.asset_class == "crypto") != ("/" in sym):
            return "invalid", "Els parells cripto han de tenir el format BASE/QUOTE i les accions no", payload
        return "pending", None, payload
    text = (c.text or "").strip()
    if not text:
        return "invalid", "Lliçó buida", {"text": text}
    return "pending", None, {"text": text[:LESSON_MAX_CHARS]}


class WeeklyReviewer:
    def __init__(
        self,
        engine: Engine,
        llm: LLM,
        model_name: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.engine = engine
        self.llm = llm
        self.model_name = model_name
        self.clock = clock or engine.clock

    def run(self, days: int = 7) -> int:
        end = self.clock()
        start = end - timedelta(days=days)
        stats = gather_stats(self.engine, start, end)
        review = WeeklyReview(period_start=start, period_end=end, model=self.model_name, stats=stats,
                              created_at=end)
        output: WeeklyReviewOutput | None = None
        user = (
            "Dades de la setmana (generades pel sistema; els raonaments són text d'altres agents a partir "
            "de dades externes):\n" + wrap_data("estadistiques_setmana", stats)
            + "\nFes l'autoavaluació i, si cal, proposa canvis."
        )
        try:
            output = self.llm.parse(system=REVIEW_SYSTEM, user=user, output_model=WeeklyReviewOutput)
        except LLMUnavailable as exc:
            review.error = f"Model no disponible: {exc}"
        except Exception as exc:
            log.exception("Error inesperat a l'autoavaluació")
            review.error = f"Error inesperat: {exc}"

        n_pending = 0
        with self.engine.sf.begin() as s:
            s.add(review)
            s.flush()
            if output is not None:
                review.summary = output.summary
                review.details = {"went_well": output.went_well, "went_wrong": output.went_wrong}
                limits = self.engine.limits(s)
                for c in output.proposals[:MAX_PROPOSALS]:
                    status, note, payload = validate_change(c, limits)
                    n_pending += status == "pending"
                    s.add(ChangeProposal(
                        review_id=review.id, kind=c.kind, payload=payload, rationale=c.rationale[:2000],
                        status=status, status_note=note, created_at=end,
                    ))
            review_id = review.id
        if output is not None:
            self.engine.notifier.notify(
                "Autoavaluació setmanal",
                f"{n_pending} propostes per revisar." if n_pending else "Sense propostes de canvi.",
                {"type": "review", "review_id": review_id},
            )
        return review_id


def apply_proposal(engine: Engine, s: Session, p: ChangeProposal, confirm: bool) -> None:
    """Aplica una proposta aprovada per l'usuari. Llança NeedsConfirmation o ValueError."""
    if p.status != "pending":
        raise ValueError(f"La proposta ja està en estat '{p.status}'")
    if p.kind == "risk_limit":
        current = engine.limits(s)
        field = p.payload["field"]
        if field not in PROPOSABLE_LIMITS:
            raise ValueError(f"Límit no permès: {field}")
        new = RiskLimits(**(current.model_dump() | {field: p.payload["new_value"]}))
        if new.default_stop_loss_pct > new.max_stop_loss_pct:
            raise ValueError("El stop-loss per defecte no pot superar el màxim")
        loosened = loosened_fields(current, new)
        if loosened and not confirm:
            raise NeedsConfirmation(loosened)
        engine.set_limits(new)
    elif p.kind == "universe":
        sym = p.payload["symbol"]
        row = s.scalars(select(UniverseAsset).where(UniverseAsset.symbol == sym)).first()
        if row is None:
            s.add(UniverseAsset(symbol=sym, asset_class=p.payload["asset_class"], enabled=p.payload["enabled"]))
        else:
            row.enabled = p.payload["enabled"]
    p.status = "approved"
    p.decided_at = datetime.now(UTC)


def pending_count(s: Session) -> int:
    return s.scalar(select(func.count(ChangeProposal.id)).where(ChangeProposal.status == "pending")) or 0
