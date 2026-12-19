"""Motor: orquestra dades → agents → mòdul de risc → broker → diari de decisions i fiscalitat."""

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from inversio.agents.pipeline import AgentPipeline, AssetContext
from inversio.brokers.base import Broker, BrokerOrder
from inversio.data.market import MarketData, indicators
from inversio.models import (
    BotState,
    CashAccount,
    ChangeProposal,
    Decision,
    EquitySnapshot,
    Order,
    Position,
    RiskLimitsRow,
    UniverseAsset,
)
from inversio.notifications import Notifier
from inversio.risk import PortfolioView, Proposal, RiskLimits, RiskManager, daily_pnl_pct, drawdown_pct
from inversio.tax.fifo import has_recent_realized_loss, record_acquisition, record_disposal

log = logging.getLogger(__name__)

Group = Literal["stock", "crypto"]

DEFAULT_UNIVERSE: list[tuple[str, str, str]] = [
    ("SPY", "etf", "SPDR S&P 500 ETF"),
    ("QQQ", "etf", "Invesco QQQ"),
    ("AAPL", "stock", "Apple"),
    ("MSFT", "stock", "Microsoft"),
    ("NVDA", "stock", "NVIDIA"),
    ("BTC/EUR", "crypto", "Bitcoin"),
    ("ETH/EUR", "crypto", "Ether"),
]

KILL_SLIPPAGE = Decimal("0.01")

# Llibres interns dels brokers reals. Una base de dades no pot barrejar paper i live (fiscalitat).
LIVE_BROKER_NAMES = frozenset({"ibkr-live", "kraken"})
MAX_LESSONS = 10


def group_of(asset_class: str) -> Group:
    return "crypto" if asset_class == "crypto" else "stock"


@dataclass
class EngineConfig:
    stock_starting_cash_eur: Decimal = Decimal("10000")
    crypto_starting_cash_eur: Decimal = Decimal("2000")
    slippage: Decimal = Decimal("0.002")
    timezone: str = "Europe/Madrid"
    model_name: str | None = None
    mode: Literal["paper", "live"] = "paper"
    # Mode live: import màxim d'una compra.
    max_order_eur: Decimal | None = None


class Engine:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        market: MarketData,
        brokers: dict[Group, Broker],
        pipeline: AgentPipeline,
        notifier: Notifier,
        config: EngineConfig | None = None,
        clock: Callable[[], datetime] | None = None,
    ):
        self.sf = session_factory
        self.market = market
        self.brokers = brokers
        self.pipeline = pipeline
        self.notifier = notifier
        self.config = config or EngineConfig()
        self.clock = clock or (lambda: datetime.now(UTC))
        self.tz = ZoneInfo(self.config.timezone)
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ inicialització

    def _check_book_mode(self, s: Session) -> None:
        """Una base de dades és o paper o live: mai totes dues (els lots fiscals han de ser reals)."""
        live = self.config.mode == "live"
        for broker in self.brokers.values():
            if (broker.name in LIVE_BROKER_NAMES) != live:
                raise RuntimeError(f"El broker {broker.name} no correspon al mode {self.config.mode}.")
        used = set(s.scalars(select(Order.broker).distinct())) | set(s.scalars(select(Position.broker).distinct()))
        foreign = {b for b in used if (b in LIVE_BROKER_NAMES) != live}
        if foreign:
            raise RuntimeError(
                f"La base de dades conté operacions d'un altre mode ({', '.join(sorted(foreign))}). "
                "Fes servir una base de dades separada per al mode live (p. ex. POSTGRES_DB=inversio_live)."
            )

    def initialize(self) -> None:
        with self.sf.begin() as s:
            self._check_book_mode(s)
            if s.get(BotState, 1) is None:
                s.add(BotState(id=1, status="running", peak_equity_eur=Decimal(0)))
            if s.get(RiskLimitsRow, 1) is None:
                s.add(RiskLimitsRow(id=1, data=RiskLimits().model_dump()))
            starting = {
                "stock": self.config.stock_starting_cash_eur,
                "crypto": self.config.crypto_starting_cash_eur,
            }
            for group, broker in self.brokers.items():
                if s.get(CashAccount, broker.name) is None:
                    s.add(CashAccount(broker=broker.name, cash_eur=starting[group]))
            if s.scalars(select(UniverseAsset).limit(1)).first() is None:
                for sym, cls, name in DEFAULT_UNIVERSE:
                    s.add(UniverseAsset(symbol=sym, asset_class=cls, name=name, enabled=True))

    # ------------------------------------------------------------------ estat i límits

    def limits(self, s: Session) -> RiskLimits:
        row = s.get(RiskLimitsRow, 1)
        return RiskLimits(**row.data) if row else RiskLimits()

    def set_limits(self, limits: RiskLimits) -> None:
        with self.sf.begin() as s:
            row = s.get(RiskLimitsRow, 1)
            if row is None:
                s.add(RiskLimitsRow(id=1, data=limits.model_dump()))
            else:
                row.data = limits.model_dump()

    def state(self, s: Session) -> BotState:
        st = s.get(BotState, 1)
        if st is None:
            st = BotState(id=1, status="running", peak_equity_eur=Decimal(0))
            s.add(st)
            s.flush()
        return st

    def set_status(self, status: str, reason: str | None = None) -> None:
        with self.sf.begin() as s:
            st = self.state(s)
            if status == "running" and st.status == "halted":
                # En reprendre després d'un drawdown, el pic es reinicia al patrimoni actual.
                st.peak_equity_eur = self._equity(s)[0]
            st.status = status
            st.reason = reason

    # ------------------------------------------------------------------ cartera

    def _today_start_utc(self) -> datetime:
        local = self.clock().astimezone(self.tz)
        return datetime.combine(local.date(), time(0), tzinfo=self.tz).astimezone(UTC)

    def refresh_prices(self, s: Session) -> None:
        for p in s.scalars(select(Position)):
            try:
                q = self.market.quote(p.symbol, p.asset_class)
                p.last_price = q.price
                p.last_eur_per_unit = self.market.eur_per_unit(p.currency)
                p.last_price_at = self.clock()
            except Exception as exc:
                log.warning("No s'ha pogut actualitzar el preu de %s: %s", p.symbol, exc)

    @staticmethod
    def position_value_eur(p: Position) -> Decimal:
        if p.last_price is None or p.last_eur_per_unit is None:
            return p.cost_eur
        return p.qty * p.last_price * p.last_eur_per_unit

    def _equity(self, s: Session) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        cash = sum((c.cash_eur for c in s.scalars(select(CashAccount))), Decimal(0))
        stock = Decimal(0)
        crypto = Decimal(0)
        for p in s.scalars(select(Position)):
            v = self.position_value_eur(p)
            if p.asset_class == "crypto":
                crypto += v
            else:
                stock += v
        return cash + stock + crypto, cash, stock, crypto

    def _day_start_equity(self, s: Session, current: Decimal) -> Decimal:
        start = self._today_start_utc()
        snap = s.scalars(
            select(EquitySnapshot).where(EquitySnapshot.taken_at < start).order_by(EquitySnapshot.taken_at.desc()).limit(1)
        ).first()
        if snap is None:
            snap = s.scalars(
                select(EquitySnapshot).where(EquitySnapshot.taken_at >= start).order_by(EquitySnapshot.taken_at).limit(1)
            ).first()
        return snap.equity_eur if snap else current

    def _trades_today(self, s: Session) -> int:
        return s.scalar(
            select(func.count(Order.id)).where(
                Order.created_at >= self._today_start_utc(),
                Order.source == "agent",
                Order.status != "rejected",
            )
        ) or 0

    def portfolio_view(self, s: Session, group: Group) -> PortfolioView:
        equity, _, _, crypto = self._equity(s)
        st = self.state(s)
        broker = self.brokers.get(group)
        cash_row = s.get(CashAccount, broker.name) if broker else None
        positions = list(s.scalars(select(Position)))
        return PortfolioView(
            equity_eur=equity,
            cash_eur=cash_row.cash_eur if cash_row else Decimal(0),
            position_values_eur={p.symbol: self.position_value_eur(p) for p in positions},
            position_qty={p.symbol: p.qty for p in positions},
            crypto_value_eur=crypto,
            day_start_equity_eur=self._day_start_equity(s, equity),
            peak_equity_eur=max(st.peak_equity_eur, equity),
            trades_today=self._trades_today(s),
        )

    def status_summary(self) -> dict[str, Any]:
        with self.sf.begin() as s:
            equity, cash, stock, crypto = self._equity(s)
            st = self.state(s)
            view = self.portfolio_view(s, "stock")
            limits = self.limits(s)
            pending = s.scalar(select(func.count(Order.id)).where(Order.status == "pending")) or 0
            return {
                "status": st.status,
                "reason": st.reason,
                "mode": self.config.mode,
                "equity_eur": str(equity.quantize(Decimal("0.01"))),
                "cash_eur": str(cash.quantize(Decimal("0.01"))),
                "stock_value_eur": str(stock.quantize(Decimal("0.01"))),
                "crypto_value_eur": str(crypto.quantize(Decimal("0.01"))),
                "day_pnl_eur": str((equity - view.day_start_equity_eur).quantize(Decimal("0.01"))),
                "day_pnl_pct": round(daily_pnl_pct(view), 3),
                "peak_equity_eur": str(view.peak_equity_eur.quantize(Decimal("0.01"))),
                "drawdown_pct": round(drawdown_pct(view), 3),
                "trades_today": view.trades_today,
                "max_trades_per_day": limits.max_trades_per_day,
                "pending_orders": pending,
                "updated_at": st.updated_at.isoformat() if st.updated_at else None,
            }

    # ------------------------------------------------------------------ fotos i drawdown

    def snapshot(self) -> EquitySnapshot:
        with self._lock, self.sf.begin() as s:
            self.refresh_prices(s)
            equity, cash, stock, crypto = self._equity(s)
            snap = EquitySnapshot(
                taken_at=self.clock(), equity_eur=equity, cash_eur=cash, stock_value_eur=stock, crypto_value_eur=crypto
            )
            s.add(snap)
            st = self.state(s)
            if equity > st.peak_equity_eur:
                st.peak_equity_eur = equity
            self._check_drawdown(s)
            return snap

    def _check_drawdown(self, s: Session) -> bool:
        """Retorna True si s'ha aturat el bot per drawdown."""
        st = self.state(s)
        limits = self.limits(s)
        view = self.portfolio_view(s, "stock")
        dd = drawdown_pct(view)
        if dd >= limits.max_drawdown_pct and st.status == "running":
            st.status = "halted"
            st.reason = f"Drawdown del {dd:.2f} % (màx. {limits.max_drawdown_pct} %)"
            self.notifier.notify("Bot aturat per drawdown", st.reason, {"type": "halt"})
            return True
        return False

    # ------------------------------------------------------------------ ordres

    def _place(
        self,
        s: Session,
        *,
        symbol: str,
        asset_class: str,
        currency: str,
        side: str,
        qty: Decimal,
        limit_price: Decimal,
        source: str,
        decision_id: int | None = None,
        stop_price: Decimal | None = None,
        target_price: Decimal | None = None,
    ) -> Order:
        broker = self.brokers[group_of(asset_class)]
        if side == "sell":
            pos = s.scalars(select(Position).where(Position.symbol == symbol)).first()
            held = pos.qty if pos else Decimal(0)
            if qty > held:
                raise ValueError(f"Venda de {qty} {symbol} supera la posició ({held}): vendes en curt prohibides.")
        order = Order(
            symbol=symbol,
            asset_class=asset_class,
            broker=broker.name,
            side=side,
            qty=qty,
            limit_price=limit_price,
            currency=currency,
            status="pending",
            source=source,
            decision_id=decision_id,
            stop_price=stop_price,
            target_price=target_price,
            created_at=self.clock(),
        )
        s.add(order)
        s.flush()
        try:
            res = broker.place_limit_order(
                symbol=symbol, asset_class=asset_class, side=side,  # type: ignore[arg-type]
                qty=qty, limit_price=limit_price, currency=currency,
            )
        except Exception as exc:
            order.status = "rejected"
            order.note = f"Error del broker: {exc}"
            log.warning("Ordre rebutjada pel broker (%s %s): %s", side, symbol, exc)
            return order
        order.broker_order_id = res.broker_order_id
        self._apply_broker_update(s, order, res)
        return order

    def _apply_broker_update(self, s: Session, order: Order, res: BrokerOrder) -> None:
        if res.status == "filled" and res.fill is not None:
            self._apply_fill(s, order, res)
        elif res.status in ("cancelled", "rejected"):
            order.status = res.status
            order.note = res.message

    def _apply_fill(self, s: Session, order: Order, res: BrokerOrder) -> None:
        fill = res.fill
        assert fill is not None
        fx = self.market.eur_per_unit(order.currency)
        order.status = "filled"
        order.filled_qty = fill.qty
        order.avg_price = fill.avg_price
        order.fee = fill.fee
        order.eur_per_unit = fx
        order.filled_at = fill.filled_at
        gross_eur = fill.qty * fill.avg_price * fx
        fee_eur = fill.fee * fx
        cash = s.get(CashAccount, order.broker)
        if cash is None:
            cash = CashAccount(broker=order.broker, cash_eur=Decimal(0))
            s.add(cash)
        pos = s.scalars(select(Position).where(Position.symbol == order.symbol)).first()

        if order.side == "buy":
            cost_eur = gross_eur + fee_eur
            cash.cash_eur -= cost_eur
            if pos is None:
                pos = Position(
                    symbol=order.symbol,
                    asset_class=order.asset_class,
                    broker=order.broker,
                    currency=order.currency,
                    qty=Decimal(0),
                    cost_eur=Decimal(0),
                    opened_at=fill.filled_at,
                )
                s.add(pos)
            pos.qty += fill.qty
            pos.cost_eur += cost_eur
            pos.last_price = fill.avg_price
            pos.last_eur_per_unit = fx
            pos.last_price_at = fill.filled_at
            if order.stop_price is not None:
                pos.stop_price = order.stop_price
            if order.target_price is not None:
                pos.target_price = order.target_price
            record_acquisition(
                s, symbol=order.symbol, asset_class=order.asset_class, at=fill.filled_at,
                qty=fill.qty, cost_eur=cost_eur, order_id=order.id,
            )
            title = f"Compra executada: {order.symbol}"
        else:
            proceeds_eur = gross_eur - fee_eur
            cash.cash_eur += proceeds_eur
            if pos is not None:
                frac = min(fill.qty / pos.qty, Decimal(1)) if pos.qty > 0 else Decimal(1)
                pos.cost_eur -= pos.cost_eur * frac
                pos.qty -= fill.qty
                if pos.qty <= 0:
                    s.delete(pos)
            d = record_disposal(
                s, symbol=order.symbol, asset_class=order.asset_class, at=fill.filled_at,
                qty=fill.qty, proceeds_eur=proceeds_eur, order_id=order.id,
            )
            labels = {"stop": "Stop-loss executat", "target": "Objectiu assolit", "kill": "Venda d'emergència"}
            title = f"{labels.get(order.source, 'Venda executada')}: {order.symbol}"
            title += f" ({'+' if d.gain_eur >= 0 else ''}{d.gain_eur.quantize(Decimal('0.01'))} €)"
        s.flush()
        self.notifier.notify(
            title,
            f"{order.side} {fill.qty} a {fill.avg_price} {order.currency}",
            {"type": "order", "order_id": order.id, "source": order.source},
        )

    def sync_orders(self) -> int:
        """Consulta les ordres pendents al broker i aplica les execucions. Retorna quantes s'han tancat."""
        changed = 0
        with self._lock, self.sf.begin() as s:
            for order in s.scalars(select(Order).where(Order.status == "pending")).all():
                broker = self.brokers.get(group_of(order.asset_class))
                if broker is None or order.broker_order_id is None:
                    continue
                try:
                    res = broker.order_status(order.broker_order_id)
                except Exception as exc:
                    log.warning("No s'ha pogut consultar l'ordre %s: %s", order.id, exc)
                    continue
                before = order.status
                self._apply_broker_update(s, order, res)
                if order.status != before:
                    changed += 1
        return changed

    def _has_pending(self, s: Session, symbol: str, side: str | None = None) -> bool:
        stmt = select(Order.id).where(Order.symbol == symbol, Order.status == "pending")
        if side:
            stmt = stmt.where(Order.side == side)
        return s.scalars(stmt).first() is not None

    # ------------------------------------------------------------------ cicle d'agents

    def _context(self, s: Session, symbol: str, asset_class: str) -> tuple[AssetContext, Decimal, str]:
        bars = self.market.history(symbol, asset_class)
        quote = self.market.quote(symbol, asset_class)
        news = [
            {"titol": n.title, "resum": n.summary[:600], "font": n.source,
             "data": n.published_at.isoformat() if n.published_at else None}
            for n in self.market.news(symbol, asset_class)
        ]
        fundamentals = None
        if asset_class != "crypto":
            try:
                fundamentals = self.market.fundamentals(symbol)
            except Exception as exc:
                log.warning("Sense fonaments per a %s: %s", symbol, exc)
        pos = s.scalars(select(Position).where(Position.symbol == symbol)).first()
        position = None
        if pos:
            value = self.position_value_eur(pos)
            position = {
                "quantitat": str(pos.qty),
                "cost_eur": str(pos.cost_eur.quantize(Decimal("0.01"))),
                "valor_eur": str(value.quantize(Decimal("0.01"))),
                "pnl_pct": round(float((value / pos.cost_eur - 1) * 100), 2) if pos.cost_eur else None,
                "stop": str(pos.stop_price) if pos.stop_price else None,
                "objectiu": str(pos.target_price) if pos.target_price else None,
                "obert_el": pos.opened_at.date().isoformat(),
            }
        equity, cash, stock, crypto = self._equity(s)
        portfolio = {
            "patrimoni_eur": str(equity.quantize(Decimal("0.01"))),
            "efectiu_eur": str(cash.quantize(Decimal("0.01"))),
            "pes_accions_pct": round(float(stock / equity * 100), 2) if equity else 0,
            "pes_cripto_pct": round(float(crypto / equity * 100), 2) if equity else 0,
            "posicions": [p.symbol for p in s.scalars(select(Position))],
        }
        lessons = [
            str(p.payload.get("text", ""))[:400]
            for p in s.scalars(
                select(ChangeProposal)
                .where(ChangeProposal.kind == "lesson", ChangeProposal.status == "approved")
                .order_by(ChangeProposal.id.desc())
                .limit(MAX_LESSONS)
            )
        ]
        ctx = AssetContext(
            symbol=symbol,
            asset_class=asset_class,
            indicators=indicators(bars) | {"last_price": float(quote.price), "currency": quote.currency},
            news=news,
            fundamentals=fundamentals,
            position=position,
            portfolio=portfolio,
            lessons=lessons,
        )
        return ctx, quote.price, quote.currency

    def run_cycle(self, group: Group) -> dict[str, Any]:
        cycle_id = f"{group}-{self.clock().strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
        summary: dict[str, Any] = {"cycle_id": cycle_id, "group": group, "decisions": [], "skipped": None}
        if group not in self.brokers:
            summary["skipped"] = "No hi ha cap broker configurat per a aquest grup"
            return summary
        with self._lock:
            self.sync_orders()
            with self.sf.begin() as s:
                st = self.state(s)
                if st.status != "running":
                    summary["skipped"] = f"Bot en estat '{st.status}'"
                    return summary
            self.snapshot()
            with self.sf.begin() as s:
                if self.state(s).status != "running":
                    summary["skipped"] = "Bot aturat per drawdown"
                    return summary
                classes = ("crypto",) if group == "crypto" else ("stock", "etf")
                assets = [
                    (a.symbol, a.asset_class)
                    for a in s.scalars(
                        select(UniverseAsset).where(UniverseAsset.enabled.is_(True), UniverseAsset.asset_class.in_(classes))
                    )
                ]
                held = [
                    (p.symbol, p.asset_class)
                    for p in s.scalars(select(Position).where(Position.asset_class.in_(classes)))
                ]
            for sym, cls in held:
                if sym not in {a[0] for a in assets}:
                    assets.append((sym, cls))

            for symbol, asset_class in assets:
                try:
                    summary["decisions"].append(self._decide(cycle_id, symbol, asset_class))
                except Exception as exc:
                    log.exception("Error processant %s", symbol)
                    with self.sf.begin() as s:
                        s.add(Decision(
                            cycle_id=cycle_id, symbol=symbol, asset_class=asset_class, action="none",
                            error=f"Error del motor: {exc}", created_at=self.clock(),
                            model=self.config.model_name,
                        ))
                    summary["decisions"].append({"symbol": symbol, "error": str(exc)})
                with self.sf.begin() as s:
                    if self.state(s).status != "running":
                        summary["skipped"] = "Bot aturat durant el cicle"
                        break
        return summary

    def _decide(self, cycle_id: str, symbol: str, asset_class: str) -> dict[str, Any]:
        with self.sf.begin() as s:
            ctx, price, currency = self._context(s, symbol, asset_class)
        run = self.pipeline.run(ctx)  # crides a Claude fora de la transacció

        with self.sf.begin() as s:
            decision = Decision(
                cycle_id=cycle_id,
                symbol=symbol,
                asset_class=asset_class,
                model=self.config.model_name,
                analysts=run.reports,
                created_at=self.clock(),
            )
            s.add(decision)
            if run.decision is None:
                decision.action = "none"
                decision.error = run.error or "Sense decisió"
                decision.risk_reasons = ["No s'opera: el model ha declinat o ha fallat."]
                return {"symbol": symbol, "action": "none", "error": decision.error}

            d = run.decision
            decision.action = d.action
            decision.confidence = d.confidence
            decision.size_pct = d.position_size_pct
            decision.stop_loss_pct = d.stop_loss_pct
            decision.target_pct = d.target_pct
            decision.horizon_days = d.horizon_days
            decision.rationale = d.rationale

            if self._has_pending(s, symbol):
                decision.risk_reasons = ["Ja hi ha una ordre pendent per a aquest actiu."]
                return {"symbol": symbol, "action": d.action, "approved": False}

            group = group_of(asset_class)
            view = self.portfolio_view(s, group)
            limits = self.limits(s)
            proposal = Proposal(
                symbol=symbol,
                asset_class=asset_class,  # type: ignore[arg-type]
                action=d.action,
                confidence=d.confidence,
                size_pct=d.position_size_pct,
                stop_loss_pct=d.stop_loss_pct,
                target_pct=d.target_pct,
                price=price,
                eur_per_unit=self.market.eur_per_unit(currency),
                lot_step=self.brokers[group].lot_step(symbol, asset_class),
            )
            verdict = RiskManager(limits, self.config.slippage, self.config.max_order_eur).evaluate(
                proposal, view, recent_realized_loss=has_recent_realized_loss(s, symbol, self.clock())
            )
            decision.risk_approved = verdict.approved
            decision.risk_reasons = verdict.reasons
            if verdict.halt_bot:
                st = self.state(s)
                if st.status == "running":
                    st.status = "halted"
                    st.reason = verdict.reasons[0]
                    self.notifier.notify("Bot aturat per drawdown", st.reason, {"type": "halt"})
            if not verdict.approved or verdict.side is None or verdict.limit_price is None:
                return {"symbol": symbol, "action": d.action, "approved": False, "reasons": verdict.reasons}

            s.flush()
            order = self._place(
                s,
                symbol=symbol,
                asset_class=asset_class,
                currency=currency,
                side=verdict.side,
                qty=verdict.qty,
                limit_price=verdict.limit_price,
                source="agent",
                decision_id=decision.id,
                stop_price=verdict.stop_price,
                target_price=verdict.target_price,
            )
            decision.order_id = order.id
            return {
                "symbol": symbol, "action": d.action, "approved": True,
                "order_id": order.id, "order_status": order.status,
            }

    # ------------------------------------------------------------------ stops i aturada

    def check_stops(self) -> list[int]:
        """Revisa stop-loss i objectius. Funciona també amb el bot en pausa (protegeix el capital)."""
        placed: list[int] = []
        self.sync_orders()
        with self._lock, self.sf.begin() as s:
            if self.state(s).status == "killed":
                return placed
            for pos in list(s.scalars(select(Position))):
                if self._has_pending(s, pos.symbol, "sell"):
                    continue
                try:
                    q = self.market.quote(pos.symbol, pos.asset_class)
                except Exception as exc:
                    log.warning("Sense preu per revisar el stop de %s: %s", pos.symbol, exc)
                    continue
                pos.last_price = q.price
                pos.last_eur_per_unit = self.market.eur_per_unit(pos.currency)
                pos.last_price_at = self.clock()
                source = None
                if pos.stop_price is not None and q.price <= pos.stop_price:
                    source = "stop"
                elif pos.target_price is not None and q.price >= pos.target_price:
                    source = "target"
                if source is None:
                    continue
                limit = (q.price * (1 - self.config.slippage)).quantize(Decimal("0.0001"))
                order = self._place(
                    s, symbol=pos.symbol, asset_class=pos.asset_class, currency=pos.currency,
                    side="sell", qty=pos.qty, limit_price=limit, source=source,
                )
                placed.append(order.id)
        return placed

    def kill(self, reason: str = "Aturada d'emergència des de l'app") -> dict[str, Any]:
        """Atura el bot, cancel·la ordres pendents i ven totes les posicions amb ordres limitades."""
        with self._lock:
            with self.sf.begin() as s:
                st = self.state(s)
                st.status = "killed"
                st.reason = reason
                for order in s.scalars(select(Order).where(Order.status == "pending")).all():
                    broker = self.brokers.get(group_of(order.asset_class))
                    try:
                        if broker and order.broker_order_id:
                            broker.cancel(order.broker_order_id)
                        order.status = "cancelled"
                        order.note = "Cancel·lada per l'aturada d'emergència"
                    except Exception as exc:
                        log.warning("No s'ha pogut cancel·lar l'ordre %s: %s", order.id, exc)
            sold: list[int] = []
            errors: list[str] = []
            with self.sf.begin() as s:
                for pos in list(s.scalars(select(Position))):
                    try:
                        q = self.market.quote(pos.symbol, pos.asset_class)
                        limit = (q.price * (1 - KILL_SLIPPAGE)).quantize(Decimal("0.0001"))
                        order = self._place(
                            s, symbol=pos.symbol, asset_class=pos.asset_class, currency=pos.currency,
                            side="sell", qty=pos.qty, limit_price=limit, source="kill",
                        )
                        sold.append(order.id)
                    except Exception as exc:
                        errors.append(f"{pos.symbol}: {exc}")
            self.notifier.notify(
                "Aturada d'emergència",
                f"Bot aturat. {len(sold)} ordres de venda enviades." + (f" Errors: {len(errors)}" if errors else ""),
                {"type": "kill"},
            )
            return {"status": "killed", "sell_orders": sold, "errors": errors}

    # ------------------------------------------------------------------ utilitats

    def equity_since(self, days: int) -> list[EquitySnapshot]:
        with self.sf() as s:
            since = self.clock() - timedelta(days=days)
            return list(
                s.scalars(select(EquitySnapshot).where(EquitySnapshot.taken_at >= since).order_by(EquitySnapshot.taken_at))
            )
