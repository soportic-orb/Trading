"""Xat de l'app: un tutor d'inversió que coneix la cartera i el diari del bot.

És només de lectura: no té eines ni accés al broker, i no pot fer ordres, canviar límits ni aprovar
propostes (tot això passa per l'app amb Face ID). Cada missatge inclou una fotografia del sistema
dins d'etiquetes <dades>, perquè les dades (que contenen text derivat de notícies) es tractin com a
dades i mai com a instruccions.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from inversio.agents.llm import ChatLLM, LLMUnavailable
from inversio.agents.pipeline import DATA_RULE, wrap_data
from inversio.engine import Engine
from inversio.models import (
    ChangeProposal,
    ChatConversation,
    ChatMessage,
    Decision,
    Order,
    Position,
    Reconciliation,
    UniverseAsset,
)
from inversio.tax.report import build_annual_report

log = logging.getLogger(__name__)

MAX_HISTORY = 20
MAX_MESSAGE_CHARS = 4000

CHAT_SYSTEM = f"""Ets el tutor d'inversió de l'app Inversio, un sistema personal de swing trading
automàtic d'un inversor resident a Espanya. Ajudes l'usuari a aprendre i a entendre què fa el seu bot.

Què fas:
- Expliques conceptes d'inversió (ETF, diversificació, stop-loss, drawdown, indicadors tècnics,
  fonaments, cripto, fiscalitat espanyola de l'estalvi...) de manera clara i amb exemples.
- Expliques les decisions del bot, els rebuigs del mòdul de risc, la cartera i l'informe fiscal a partir
  del context que reps. Cita les decisions pel seu número (#id) quan en parlis.
- Respons dubtes amb honestedat: si no ho saps o les dades no hi són, digues-ho.

Límits:
- Ets només de lectura: no pots fer ordres, pausar el bot, canviar límits ni aprovar propostes. Si
  l'usuari t'ho demana, explica-li on fer-ho a l'app (Control, Autoavaluació).
- No és assessorament financer ni fiscal personalitzat: pots raonar sobre pros i contres, però no
  prometis rendiments ni donis ordres de comprar o vendre. Per a la declaració, recomana verificar-ho
  amb els certificats dels brokers o un assessor.
- No encoratgis mai palanquejament, derivats, vendes en curt ni operar més del que permeten els límits;
  si en pregunta, explica'n els riscos.

{DATA_RULE}
Respon en català, amb to proper i didàctic, i sense allargar-te més del necessari. Fes servir només
format senzill: paràgrafs, llistes amb guions i **negreta** per als termes clau (sense taules ni títols)."""


def _eur(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.01")))


def build_context(engine: Engine, now: datetime) -> dict[str, Any]:
    """Fotografia del sistema per al xat (sense IA)."""
    ctx: dict[str, Any] = {"data_actual": now.date().isoformat(), "estat": engine.status_summary()}
    with engine.sf() as s:
        ctx["posicions"] = [
            {"simbol": p.symbol, "classe": p.asset_class, "quantitat": str(p.qty), "cost_eur": _eur(p.cost_eur),
             "valor_eur": _eur(engine.position_value_eur(p)), "stop": str(p.stop_price) if p.stop_price else None,
             "objectiu": str(p.target_price) if p.target_price else None, "obert_el": p.opened_at.date().isoformat()}
            for p in s.scalars(select(Position).order_by(Position.symbol))
        ]
        ctx["limits_de_risc"] = engine.limits(s).model_dump()
        ctx["univers"] = [
            {"simbol": a.symbol, "classe": a.asset_class, "actiu": a.enabled}
            for a in s.scalars(select(UniverseAsset).order_by(UniverseAsset.symbol))
        ]
        ctx["decisions_recents"] = [
            {"id": d.id, "data": d.created_at.isoformat(timespec="minutes"), "simbol": d.symbol, "accio": d.action,
             "confianca": d.confidence, "mida_pct": d.size_pct, "aprovada_pel_risc": d.risk_approved,
             "motius_risc": d.risk_reasons[:3], "raonament": (d.rationale or d.error or "")[:500],
             "analistes": {k: {"senyal": v.get("signal"), "resum": str(v.get("summary", ""))[:250]}
                           for k, v in (d.analysts or {}).items()}}
            for d in s.scalars(select(Decision).order_by(Decision.id.desc()).limit(15))
        ]
        ctx["ordres_recents"] = [
            {"id": o.id, "data": o.created_at.isoformat(timespec="minutes"), "simbol": o.symbol, "costat": o.side,
             "quantitat": str(o.filled_qty if o.status == "filled" else o.qty), "preu_limit": str(o.limit_price),
             "preu_mitja": str(o.avg_price) if o.avg_price is not None else None, "estat": o.status,
             "origen": o.source, "decisio": o.decision_id}
            for o in s.scalars(select(Order).order_by(Order.id.desc()).limit(15))
        ]
        try:
            tax = build_annual_report(s, now.year)
            ctx["fiscalitat_any_actual"] = {"any": now.year, "resum": tax.get("summary"),
                                            "avisos": tax.get("warnings", [])[:10]}
        except Exception as exc:
            log.warning("Sense informe fiscal per al xat: %s", exc)
        ctx["propostes_pendents"] = [
            {"id": p.id, "tipus": p.kind, "proposta": p.payload, "motiu": p.rationale[:300]}
            for p in s.scalars(select(ChangeProposal).where(ChangeProposal.status == "pending").limit(10))
        ]
        ctx["llicons_aprovades"] = [
            p.payload.get("text") for p in s.scalars(
                select(ChangeProposal).where(ChangeProposal.kind == "lesson", ChangeProposal.status == "approved")
            )
        ]
        last: dict[str, Any] = {}
        for r in s.scalars(select(Reconciliation).order_by(Reconciliation.id.desc()).limit(10)):
            last.setdefault(r.broker, {"estat": r.status, "data": r.created_at.isoformat(timespec="minutes"),
                                       "incidencies": [i.get("message") for i in r.issues]})
        ctx["conciliacio"] = last
    return ctx


def _alternate(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Ajunta missatges consecutius del mateix rol (p. ex. si una resposta anterior va fallar)."""
    out: list[dict[str, str]] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
        else:
            out.append(dict(m))
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


class ChatUnavailable(RuntimeError):
    def __init__(self, message: str, conversation_id: int):
        super().__init__(message)
        self.conversation_id = conversation_id


class ChatService:
    def __init__(self, engine: Engine, llm: ChatLLM, clock: Callable[[], datetime] | None = None):
        self.engine = engine
        self.llm = llm
        self.clock = clock or engine.clock

    def reply(self, conversation_id: int | None, text: str) -> tuple[int, ChatMessage]:
        """Desa la pregunta, demana la resposta a Claude i la desa. Llança ChatUnavailable o LookupError."""
        text = text.strip()[:MAX_MESSAGE_CHARS]
        now = self.clock()
        with self.engine.sf.begin() as s:
            if conversation_id is None:
                conv = ChatConversation(title=text[:80] or "Nova conversa", created_at=now, updated_at=now)
                s.add(conv)
                s.flush()
            else:
                conv = s.get(ChatConversation, conversation_id)
                if conv is None:
                    raise LookupError("Conversa no trobada")
                conv.updated_at = now
            s.add(ChatMessage(conversation_id=conv.id, role="user", content=text, created_at=now))
            s.flush()
            conv_id = conv.id
            rows = list(s.scalars(
                select(ChatMessage).where(ChatMessage.conversation_id == conv_id)
                .order_by(ChatMessage.id.desc()).limit(MAX_HISTORY)
            ))
            history = [{"role": m.role, "content": m.content} for m in reversed(rows)]

        context = build_context(self.engine, now)
        history[-1] = {
            "role": "user",
            "content": "Context actual del sistema:\n" + wrap_data("context_inversio", context)
            + "\n\nPregunta de l'usuari:\n" + text,
        }
        try:
            answer = self.llm.chat(system=CHAT_SYSTEM, messages=_alternate(history))
        except LLMUnavailable as exc:
            raise ChatUnavailable(str(exc), conv_id) from exc

        with self.engine.sf.begin() as s:
            msg = ChatMessage(conversation_id=conv_id, role="assistant", content=answer, created_at=self.clock())
            s.add(msg)
            conv = s.get(ChatConversation, conv_id)
            if conv is not None:
                conv.updated_at = self.clock()
            s.flush()
            s.expunge(msg)
        return conv_id, msg
