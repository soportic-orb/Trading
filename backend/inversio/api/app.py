"""API de control (FastAPI). Autenticació amb token Bearer. Pensada per exposar-se només per Tailscale."""

import logging
import secrets
from concurrent.futures import ThreadPoolExecutor
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from inversio.backtest import BacktestConfig, BacktestService, estimated_llm_calls
from inversio.chat import MAX_MESSAGE_CHARS, ChatService, ChatUnavailable
from inversio.engine import Engine
from inversio.models import (
    BacktestRun,
    CashAccount,
    ChangeProposal,
    ChatConversation,
    ChatMessage,
    Decision,
    Device,
    Order,
    Position,
    Reconciliation,
    UniverseAsset,
    WeeklyReview,
)
from inversio.reconcile import reconcile
from inversio.review import NeedsConfirmation, WeeklyReviewer, apply_proposal, pending_count
from inversio.risk import RiskLimits, loosened_fields
from inversio.tax.report import build_annual_report

log = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


class KillRequest(BaseModel):
    confirm: bool = False


class RiskLimitsUpdate(RiskLimits):
    confirm: bool = Field(False, description="Obligatori (Face ID a l'app) per afluixar límits")


class ApproveRequest(BaseModel):
    confirm: bool = Field(False, description="Obligatori (Face ID a l'app) si la proposta afluixa límits")


class ChatRequest(BaseModel):
    conversation_id: int | None = None
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class BacktestRequest(BacktestConfig):
    confirm: bool = Field(False, description="Obligatori amb l'estratègia d'agents (té cost d'API)")


class DeviceIn(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    platform: Literal["ios", "android"] = "ios"


class UniverseItem(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    asset_class: Literal["stock", "etf", "crypto"]
    enabled: bool = True
    name: str | None = None

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()


class UniverseUpdate(BaseModel):
    assets: list[UniverseItem] = Field(max_length=100)


def _decision(d: Decision) -> dict[str, Any]:
    return {
        "id": d.id,
        "created_at": d.created_at.isoformat(),
        "cycle_id": d.cycle_id,
        "symbol": d.symbol,
        "asset_class": d.asset_class,
        "model": d.model,
        "action": d.action,
        "confidence": d.confidence,
        "size_pct": d.size_pct,
        "stop_loss_pct": d.stop_loss_pct,
        "target_pct": d.target_pct,
        "horizon_days": d.horizon_days,
        "rationale": d.rationale,
        "analysts": d.analysts,
        "risk_approved": d.risk_approved,
        "risk_reasons": d.risk_reasons,
        "order_id": d.order_id,
        "error": d.error,
    }


def _reconciliation(r: Reconciliation) -> dict[str, Any]:
    return {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "broker": r.broker,
        "status": r.status,
        "issues": r.issues,
        "snapshot": r.snapshot,
    }


def _proposal(p: ChangeProposal) -> dict[str, Any]:
    return {
        "id": p.id,
        "review_id": p.review_id,
        "created_at": p.created_at.isoformat(),
        "kind": p.kind,
        "payload": p.payload,
        "rationale": p.rationale,
        "status": p.status,
        "status_note": p.status_note,
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
    }


def _review(r: WeeklyReview, proposals: list[ChangeProposal] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "period_start": r.period_start.isoformat(),
        "period_end": r.period_end.isoformat(),
        "model": r.model,
        "summary": r.summary,
        "error": r.error,
    }
    if proposals is not None:
        out |= {"details": r.details, "stats": r.stats, "proposals": [_proposal(p) for p in proposals]}
    return out


def _chat_message(m: ChatMessage) -> dict[str, Any]:
    return {"id": m.id, "created_at": m.created_at.isoformat(), "role": m.role, "content": m.content}


def _d(x: Decimal | None, q: str = "0.01") -> str | None:
    return None if x is None else str(x.quantize(Decimal(q)))


def create_app(
    engine: Engine,
    api_token: str,
    backtests: BacktestService | None = None,
    reviewer: WeeklyReviewer | None = None,
    chat: ChatService | None = None,
    on_startup: Callable[[], None] | None = None,
    on_shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    if not api_token or len(api_token) < 16:
        raise ValueError("API_TOKEN ha de tenir com a mínim 16 caràcters.")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if on_startup:
            on_startup()
        yield
        if on_shutdown:
            on_shutdown()

    app = FastAPI(title="Inversio", version="0.3.0", lifespan=lifespan)
    # Un sol fil per als cicles manuals: mai dos cicles manuals alhora.
    app.state.cycle_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cycle")
    app.state.last_cycle = None
    app.state.last_review = None

    def auth(creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> None:
        if creds is None or not secrets.compare_digest(creds.credentials.encode(), api_token.encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token no vàlid", headers={"WWW-Authenticate": "Bearer"})

    def db() -> Any:
        with engine.sf() as s:
            yield s

    Auth = Depends(auth)
    DB = Annotated[Session, Depends(db)]

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/status", dependencies=[Auth])
    def get_status(s: DB) -> dict[str, Any]:
        last = {}
        for r in s.scalars(select(Reconciliation).order_by(Reconciliation.id.desc()).limit(20)):
            last.setdefault(r.broker, {"status": r.status, "created_at": r.created_at.isoformat()})
        return engine.status_summary() | {"pending_proposals": pending_count(s), "reconciliation": last}

    @app.get("/portfolio", dependencies=[Auth])
    def portfolio(s: DB) -> dict[str, Any]:
        positions = []
        for p in s.scalars(select(Position).order_by(Position.symbol)):
            value = engine.position_value_eur(p)
            positions.append(
                {
                    "symbol": p.symbol,
                    "asset_class": p.asset_class,
                    "broker": p.broker,
                    "qty": str(p.qty),
                    "currency": p.currency,
                    "last_price": _d(p.last_price, "0.0001"),
                    "value_eur": _d(value),
                    "cost_eur": _d(p.cost_eur),
                    "pnl_eur": _d(value - p.cost_eur),
                    "pnl_pct": round(float((value / p.cost_eur - 1) * 100), 2) if p.cost_eur else None,
                    "stop_price": _d(p.stop_price, "0.0001"),
                    "target_price": _d(p.target_price, "0.0001"),
                    "opened_at": p.opened_at.isoformat(),
                    "price_updated_at": p.last_price_at.isoformat() if p.last_price_at else None,
                }
            )
        cash = [{"broker": c.broker, "cash_eur": _d(c.cash_eur)} for c in s.scalars(select(CashAccount))]
        return {"positions": positions, "cash": cash}

    @app.get("/decisions", dependencies=[Auth])
    def decisions(
        s: DB,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
        symbol: str | None = None,
        before_id: int | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(Decision).order_by(Decision.id.desc()).limit(limit)
        if symbol:
            stmt = stmt.where(Decision.symbol == symbol.upper())
        if before_id:
            stmt = stmt.where(Decision.id < before_id)
        return [_decision(d) for d in s.scalars(stmt)]

    @app.get("/decisions/{decision_id}", dependencies=[Auth])
    def decision(decision_id: int, s: DB) -> dict[str, Any]:
        d = s.get(Decision, decision_id)
        if d is None:
            raise HTTPException(404, "Decisió no trobada")
        return _decision(d)

    @app.get("/orders", dependencies=[Auth])
    def orders(
        s: DB,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
        status_filter: Annotated[str | None, Query(alias="status")] = None,
    ) -> list[dict[str, Any]]:
        stmt = select(Order).order_by(Order.id.desc()).limit(limit)
        if status_filter:
            stmt = stmt.where(Order.status == status_filter)
        return [
            {
                "id": o.id,
                "created_at": o.created_at.isoformat(),
                "symbol": o.symbol,
                "asset_class": o.asset_class,
                "broker": o.broker,
                "side": o.side,
                "qty": str(o.qty),
                "limit_price": str(o.limit_price),
                "currency": o.currency,
                "status": o.status,
                "source": o.source,
                "filled_qty": str(o.filled_qty),
                "avg_price": str(o.avg_price) if o.avg_price is not None else None,
                "fee": str(o.fee),
                "filled_at": o.filled_at.isoformat() if o.filled_at else None,
                "decision_id": o.decision_id,
                "note": o.note,
            }
            for o in s.scalars(stmt)
        ]

    @app.get("/equity", dependencies=[Auth])
    def equity(days: Annotated[int, Query(ge=1, le=3650)] = 30) -> list[dict[str, Any]]:
        return [
            {
                "taken_at": e.taken_at.isoformat(),
                "equity_eur": _d(e.equity_eur),
                "cash_eur": _d(e.cash_eur),
                "stock_value_eur": _d(e.stock_value_eur),
                "crypto_value_eur": _d(e.crypto_value_eur),
            }
            for e in engine.equity_since(days)
        ]

    @app.get("/tax/{year}", dependencies=[Auth])
    def tax(year: int, s: DB) -> dict[str, Any]:
        if not 2000 <= year <= 2100:
            raise HTTPException(422, "Any no vàlid")
        return build_annual_report(s, year)

    @app.post("/bot/pause", dependencies=[Auth])
    def pause() -> dict[str, Any]:
        engine.set_status("paused", "Pausat des de l'app")
        return engine.status_summary()

    @app.post("/bot/resume", dependencies=[Auth])
    def resume() -> dict[str, Any]:
        engine.set_status("running", None)
        return engine.status_summary()

    @app.post("/bot/kill", dependencies=[Auth])
    def kill(body: KillRequest) -> dict[str, Any]:
        if not body.confirm:
            raise HTTPException(400, "L'aturada d'emergència requereix confirm: true")
        return engine.kill()

    @app.post("/cycle/{group}", dependencies=[Auth], status_code=202)
    def cycle(group: Literal["stock", "crypto"]) -> dict[str, str]:
        def go() -> None:
            try:
                engine.run_cycle(group)
            except Exception:
                log.exception("Error al cicle manual %s", group)

        app.state.last_cycle = app.state.cycle_executor.submit(go)
        return {"status": "started", "group": group}

    @app.post("/devices", dependencies=[Auth], status_code=201)
    def register_device(body: DeviceIn, s: DB) -> dict[str, Any]:
        existing = s.scalars(select(Device).where(Device.token == body.token)).first()
        if existing is None:
            existing = Device(token=body.token, platform=body.platform)
            s.add(existing)
            s.commit()
        return {"id": existing.id, "token": existing.token, "platform": existing.platform}

    @app.get("/risk-limits", dependencies=[Auth])
    def get_limits(s: DB) -> dict[str, Any]:
        return engine.limits(s).model_dump()

    @app.put("/risk-limits", dependencies=[Auth])
    def put_limits(body: RiskLimitsUpdate, s: DB) -> dict[str, Any]:
        new = RiskLimits(**body.model_dump(exclude={"confirm"}))
        if new.default_stop_loss_pct > new.max_stop_loss_pct:
            raise HTTPException(422, "El stop-loss per defecte no pot superar el màxim")
        loosened = loosened_fields(engine.limits(s), new)
        if loosened and not body.confirm:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {"message": "Afluixar límits requereix confirmació (confirm: true)", "loosened": loosened},
            )
        engine.set_limits(new)
        return {"limits": new.model_dump(), "loosened": loosened}

    @app.get("/universe", dependencies=[Auth])
    def get_universe(s: DB) -> list[dict[str, Any]]:
        return [
            {"symbol": a.symbol, "asset_class": a.asset_class, "enabled": a.enabled, "name": a.name}
            for a in s.scalars(select(UniverseAsset).order_by(UniverseAsset.asset_class, UniverseAsset.symbol))
        ]

    @app.put("/universe", dependencies=[Auth])
    def put_universe(body: UniverseUpdate, s: DB) -> list[dict[str, Any]]:
        for a in body.assets:
            if a.asset_class == "crypto" and "/" not in a.symbol:
                raise HTTPException(422, f"Els parells cripto han de tenir el format BASE/QUOTE (p. ex. BTC/EUR): {a.symbol}")
        symbols = [a.symbol for a in body.assets]
        if len(set(symbols)) != len(symbols):
            raise HTTPException(422, "Símbols duplicats")
        s.execute(delete(UniverseAsset))
        for a in body.assets:
            s.add(UniverseAsset(symbol=a.symbol, asset_class=a.asset_class, enabled=a.enabled, name=a.name))
        s.commit()
        return get_universe(s)

    @app.get("/reconciliations", dependencies=[Auth])
    def list_reconciliations(s: DB, limit: Annotated[int, Query(ge=1, le=200)] = 30) -> list[dict[str, Any]]:
        stmt = select(Reconciliation).order_by(Reconciliation.id.desc()).limit(limit)
        return [_reconciliation(r) for r in s.scalars(stmt)]

    @app.post("/reconcile", dependencies=[Auth])
    def reconcile_now() -> list[dict[str, Any]]:
        return [_reconciliation(r) for r in reconcile(engine)]

    @app.get("/reviews", dependencies=[Auth])
    def list_reviews(s: DB, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        out = []
        for r in s.scalars(select(WeeklyReview).order_by(WeeklyReview.id.desc()).limit(limit)):
            props = list(s.scalars(select(ChangeProposal).where(ChangeProposal.review_id == r.id)))
            out.append(_review(r) | {
                "proposals": len(props),
                "pending_proposals": sum(1 for p in props if p.status == "pending"),
            })
        return out

    @app.get("/reviews/{review_id}", dependencies=[Auth])
    def get_review(review_id: int, s: DB) -> dict[str, Any]:
        r = s.get(WeeklyReview, review_id)
        if r is None:
            raise HTTPException(404, "Autoavaluació no trobada")
        props = list(s.scalars(select(ChangeProposal).where(ChangeProposal.review_id == r.id).order_by(ChangeProposal.id)))
        return _review(r, props)

    @app.post("/reviews/run", dependencies=[Auth], status_code=202)
    def run_review() -> dict[str, str]:
        if reviewer is None:
            raise HTTPException(503, "Autoavaluació no disponible")

        def go() -> None:
            try:
                reviewer.run()
            except Exception:
                log.exception("Error a l'autoavaluació manual")

        app.state.last_review = app.state.cycle_executor.submit(go)
        return {"status": "started"}

    @app.get("/proposals", dependencies=[Auth])
    def list_proposals(
        s: DB, status_filter: Annotated[str | None, Query(alias="status")] = "pending"
    ) -> list[dict[str, Any]]:
        stmt = select(ChangeProposal).order_by(ChangeProposal.id.desc()).limit(200)
        if status_filter:
            stmt = stmt.where(ChangeProposal.status == status_filter)
        return [_proposal(p) for p in s.scalars(stmt)]

    def _get_proposal(s: Session, proposal_id: int) -> ChangeProposal:
        p = s.get(ChangeProposal, proposal_id)
        if p is None:
            raise HTTPException(404, "Proposta no trobada")
        return p

    @app.post("/proposals/{proposal_id}/approve", dependencies=[Auth])
    def approve_proposal(proposal_id: int, body: ApproveRequest, s: DB) -> dict[str, Any]:
        p = _get_proposal(s, proposal_id)
        try:
            apply_proposal(engine, s, p, body.confirm)
        except NeedsConfirmation as exc:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {"message": "Aquesta proposta afluixa límits: requereix confirmació (confirm: true)",
                 "loosened": exc.loosened},
            ) from exc
        except (ValueError, ValidationError) as exc:
            raise HTTPException(422, str(exc)) from exc
        s.commit()
        return _proposal(p)

    @app.post("/proposals/{proposal_id}/reject", dependencies=[Auth])
    def reject_proposal(proposal_id: int, s: DB) -> dict[str, Any]:
        p = _get_proposal(s, proposal_id)
        if p.status != "pending":
            raise HTTPException(422, f"La proposta ja està en estat '{p.status}'")
        p.status = "rejected"
        p.decided_at = datetime.now(UTC)
        s.commit()
        return _proposal(p)

    @app.post("/proposals/{proposal_id}/revoke", dependencies=[Auth])
    def revoke_lesson(proposal_id: int, s: DB) -> dict[str, Any]:
        p = _get_proposal(s, proposal_id)
        if p.kind != "lesson" or p.status != "approved":
            raise HTTPException(422, "Només es poden retirar lliçons aprovades")
        p.status = "revoked"
        p.decided_at = datetime.now(UTC)
        s.commit()
        return _proposal(p)

    @app.post("/chat", dependencies=[Auth])
    def chat_message(body: ChatRequest) -> dict[str, Any]:
        if chat is None:
            raise HTTPException(503, "Xat no disponible")
        if not body.message.strip():
            raise HTTPException(422, "Missatge buit")
        try:
            conv_id, msg = chat.reply(body.conversation_id, body.message)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ChatUnavailable as exc:
            raise HTTPException(
                503, {"message": f"El tutor no pot respondre ara mateix: {exc}", "conversation_id": exc.conversation_id}
            ) from exc
        return {"conversation_id": conv_id, "message": _chat_message(msg)}

    @app.get("/chat/conversations", dependencies=[Auth])
    def chat_conversations(s: DB, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[dict[str, Any]]:
        stmt = select(ChatConversation).order_by(ChatConversation.updated_at.desc()).limit(limit)
        return [
            {"id": c.id, "title": c.title, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}
            for c in s.scalars(stmt)
        ]

    @app.get("/chat/conversations/{conversation_id}", dependencies=[Auth])
    def chat_conversation(conversation_id: int, s: DB) -> dict[str, Any]:
        c = s.get(ChatConversation, conversation_id)
        if c is None:
            raise HTTPException(404, "Conversa no trobada")
        msgs = s.scalars(select(ChatMessage).where(ChatMessage.conversation_id == c.id).order_by(ChatMessage.id))
        return {"id": c.id, "title": c.title, "messages": [_chat_message(m) for m in msgs]}

    @app.delete("/chat/conversations/{conversation_id}", dependencies=[Auth], status_code=204)
    def delete_chat_conversation(conversation_id: int, s: DB) -> None:
        c = s.get(ChatConversation, conversation_id)
        if c is None:
            raise HTTPException(404, "Conversa no trobada")
        s.execute(delete(ChatMessage).where(ChatMessage.conversation_id == c.id))
        s.delete(c)
        s.commit()

    def _bt_summary(r: BacktestRun) -> dict[str, Any]:
        cfg = r.config or {}
        metrics = (r.result or {}).get("metrics", {})
        return {
            "id": r.id,
            "created_at": r.created_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "status": r.status,
            "progress": r.progress,
            "model": r.model,
            "strategy": cfg.get("strategy"),
            "start": cfg.get("start"),
            "end": cfg.get("end"),
            "assets": [a["symbol"] for a in cfg.get("assets", [])],
            "strategy_return_pct": metrics.get("strategy", {}).get("all", {}).get("return_pct"),
            "benchmark_return_pct": metrics.get("benchmark", {}).get("all", {}).get("return_pct"),
            "error": r.error,
        }

    @app.post("/backtests", dependencies=[Auth], status_code=202)
    def start_backtest(body: BacktestRequest) -> dict[str, Any]:
        if backtests is None:
            raise HTTPException(503, "Backtesting no disponible")
        if body.end <= body.start:
            raise HTTPException(422, "La data final ha de ser posterior a la inicial")
        calls = estimated_llm_calls(body)
        if calls and not body.confirm:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {"message": "El backtest amb agents fa crides a Claude: confirma-ho (confirm: true)",
                 "estimated_llm_calls": calls},
            )
        run_id = backtests.start(BacktestConfig(**body.model_dump(exclude={"confirm"})))
        return {"id": run_id, "status": "running", "estimated_llm_calls": calls}

    @app.get("/backtests", dependencies=[Auth])
    def list_backtests(s: DB, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict[str, Any]]:
        return [_bt_summary(r) for r in s.scalars(select(BacktestRun).order_by(BacktestRun.id.desc()).limit(limit))]

    @app.get("/backtests/{run_id}", dependencies=[Auth])
    def get_backtest(run_id: int, s: DB) -> dict[str, Any]:
        r = s.get(BacktestRun, run_id)
        if r is None:
            raise HTTPException(404, "Backtest no trobat")
        return _bt_summary(r) | {"config": r.config, "result": r.result}

    return app
