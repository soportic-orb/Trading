"""Backtesting: reprodueix l'estratègia amb dades històriques i la compara amb comprar i mantenir
l'S&P 500 (SPY), en euros.

Precaucions contra el biaix d'anticipació (look-ahead):
- Cada decisió només veu les barres fins al dia de la decisió; l'ordre s'executa l'endemà.
- Amb l'estratègia d'agents, només actua l'analista tècnic: no hi ha notícies ni fonaments
  històrics fiables (els actuals filtrarien informació del futur).
- Per defecte s'anonimitzen els actius (símbol substituït i preus rebasats a 100, sense dates)
  perquè el model no reconegui el període.
- Els resultats se separen en abans i després del tall de coneixement del model: només el tram
  posterior és realment fora de mostra.
"""

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from inversio.agents.pipeline import AgentPipeline, AssetContext
from inversio.agents.schemas import TradeDecision
from inversio.data.market import Bar, MarketData, indicators
from inversio.risk import PortfolioView, Proposal, RiskLimits, RiskManager

log = logging.getLogger(__name__)

D = Decimal
BENCHMARK = "SPY"
WARMUP_DAYS = 300


class BacktestAsset(BaseModel):
    symbol: str
    asset_class: Literal["stock", "etf", "crypto"]


class BacktestConfig(BaseModel):
    assets: list[BacktestAsset] = Field(min_length=1, max_length=20)
    start: date
    end: date
    step_days: int = Field(5, ge=1, le=30, description="Dies naturals entre decisions")
    initial_cash_eur: float = Field(10000, gt=0)
    strategy: Literal["agents", "sma"] = "agents"
    anonymize: bool = True
    knowledge_cutoff: date | None = None
    limits: RiskLimits = Field(default_factory=RiskLimits)
    fee_rate: float = 0.001
    slippage: float = 0.002


def estimated_llm_calls(cfg: BacktestConfig) -> int:
    if cfg.strategy != "agents":
        return 0
    steps = max((cfg.end - cfg.start).days // cfg.step_days + 1, 0)
    return steps * len(cfg.assets) * 2  # analista tècnic + decisor


# ---------------------------------------------------------------- estratègies

Decider = Callable[[str, str, list[Bar], dict[str, Any] | None], TradeDecision | None]


def sma_strategy(symbol: str, asset_class: str, bars: list[Bar], position: dict[str, Any] | None) -> TradeDecision | None:
    """Estratègia de referència determinista (sense IA): tendència amb mitjanes mòbils."""
    ind = indicators(bars)
    close, sma50, sma200, rsi = ind.get("last_close"), ind.get("sma50"), ind.get("sma200"), ind.get("rsi14")
    if None in (close, sma50, sma200, rsi):
        return None
    atr_pct = ind.get("atr14_pct") or 3.0
    stop = min(max(2 * atr_pct, 3.0), 10.0)
    if position is None and close > sma50 > sma200 and rsi < 70:
        return TradeDecision(
            action="buy", confidence=0.7, position_size_pct=8, stop_loss_pct=stop, target_pct=3 * stop,
            horizon_days=20, rationale="Tendència alcista (preu > SMA50 > SMA200) sense sobrecompra.",
        )
    if position is not None and close < sma50:
        return TradeDecision(
            action="sell", confidence=0.7, position_size_pct=0, stop_loss_pct=stop, target_pct=0,
            horizon_days=0, rationale="El preu perd la SMA50.",
        )
    return TradeDecision(
        action="hold", confidence=0.5, position_size_pct=0, stop_loss_pct=stop, target_pct=0,
        horizon_days=0, rationale="Sense senyal.",
    )


def _rebase(bars: list[Bar]) -> list[Bar]:
    if not bars or bars[0].close == 0:
        return bars
    f = 100 / bars[0].close
    base = date(2000, 1, 1)
    return [
        Bar(base + timedelta(days=i), b.open * f, b.high * f, b.low * f, b.close * f, b.volume)
        for i, b in enumerate(bars)
    ]


def agents_strategy(pipeline: AgentPipeline, anonymize: bool) -> Decider:
    aliases: dict[str, str] = {}

    def decide(symbol: str, asset_class: str, bars: list[Bar], position: dict[str, Any] | None) -> TradeDecision | None:
        window = bars[-WARMUP_DAYS:]
        name = symbol
        if anonymize:
            name = aliases.setdefault(symbol, f"ACTIU_{chr(ord('A') + len(aliases))}")
            window = _rebase(window)
        ind = indicators(window)
        if anonymize:
            ind.pop("last_date", None)
        ctx = AssetContext(
            symbol=name,
            asset_class=asset_class,
            indicators=ind,
            news=[],
            fundamentals=None,
            position=position,
            portfolio={"nota": "Simulació històrica: només hi ha dades tècniques."},
            technical_only=True,
        )
        run = pipeline.run(ctx)
        if run.decision is None:
            log.info("Backtest: sense decisió per a %s (%s)", symbol, run.error)
        return run.decision

    return decide


# ---------------------------------------------------------------- simulació


@dataclass
class _Pos:
    qty: Decimal
    cost_eur: Decimal
    stop: Decimal | None
    target: Decimal | None


@dataclass
class _Pending:
    symbol: str
    asset_class: str
    side: str
    qty: Decimal
    limit: Decimal
    stop: Decimal | None = None
    target: Decimal | None = None


@dataclass
class Trade:
    day: date
    symbol: str
    side: str
    qty: Decimal
    price: Decimal
    reason: str
    pnl_eur: Decimal | None = None


@dataclass
class _Sim:
    cash: Decimal
    positions: dict[str, _Pos] = field(default_factory=dict)
    pending: list[_Pending] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    losses: dict[str, date] = field(default_factory=dict)  # última venda amb pèrdues per símbol
    peak: Decimal = D(0)
    halted_on: date | None = None


def _series(bars: list[Bar]) -> dict[date, Bar]:
    return {b.day: b for b in bars}


def _last_on_or_before(series: dict[date, Bar], days: list[date], day: date) -> Bar | None:
    # `days` és ordenat; cerca lineal enrere suficient per a sèries de pocs centenars de punts
    for d in reversed(days):
        if d <= day:
            return series[d]
    return None


def _metrics(points: list[tuple[date, float]]) -> dict[str, Any]:
    if len(points) < 2 or points[0][1] <= 0:
        return {"days": len(points), "return_pct": None, "cagr_pct": None, "max_drawdown_pct": None, "sharpe": None}
    values = [v for _, v in points]
    ret = values[-1] / values[0] - 1
    years = max((points[-1][0] - points[0][0]).days / 365.25, 1 / 365.25)
    cagr = (1 + ret) ** (1 / years) - 1 if ret > -1 else -1.0
    peak, mdd = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak if peak else 0)
    daily = [values[i] / values[i - 1] - 1 for i in range(1, len(values)) if values[i - 1] > 0]
    sharpe = None
    if len(daily) > 1:
        mean = sum(daily) / len(daily)
        sd = math.sqrt(sum((x - mean) ** 2 for x in daily) / (len(daily) - 1))
        sharpe = round(mean / sd * math.sqrt(252), 2) if sd > 0 else None
    return {
        "start": points[0][0].isoformat(),
        "end": points[-1][0].isoformat(),
        "days": len(points),
        "return_pct": round(ret * 100, 2),
        "cagr_pct": round(cagr * 100, 2),
        "max_drawdown_pct": round(mdd * 100, 2),
        "sharpe": sharpe,
    }


def _period(curve: list[dict[str, Any]], key: str, lo: date | None, hi: date | None) -> dict[str, Any]:
    pts = [
        (date.fromisoformat(p["date"]), p[key])
        for p in curve
        if (lo is None or date.fromisoformat(p["date"]) >= lo) and (hi is None or date.fromisoformat(p["date"]) < hi)
    ]
    return _metrics(pts)


def run_backtest(
    cfg: BacktestConfig,
    market: MarketData,
    decider: Decider,
    progress: Callable[[float], None] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    if cfg.end <= cfg.start:
        raise ValueError("La data final ha de ser posterior a la inicial")
    today = today or datetime.now(UTC).date()
    lookback = (today - cfg.start).days + WARMUP_DAYS + 10
    fee = D(str(cfg.fee_rate))
    slip = D(str(cfg.slippage))
    risk = RiskManager(cfg.limits, slip)

    # --- dades ---
    data: dict[str, list[Bar]] = {}
    currency: dict[str, str] = {}
    for a in cfg.assets:
        data[a.symbol] = [b for b in market.history(a.symbol, a.asset_class, lookback) if b.day <= cfg.end]
        currency[a.symbol] = market.quote(a.symbol, a.asset_class).currency
    bench = [b for b in market.history(BENCHMARK, "etf", lookback) if cfg.start <= b.day <= cfg.end]
    bench_ccy = market.quote(BENCHMARK, "etf").currency
    bench_series = _series(bench)
    bench_days = sorted(bench_series)
    fx: dict[str, dict[date, Bar]] = {}
    for ccy in {*currency.values(), bench_ccy} - {"EUR"}:
        fx_bars = market.history(f"EUR{ccy}=X", "fx", lookback)
        fx[ccy] = _series(fx_bars)
    fx_days = {ccy: sorted(s) for ccy, s in fx.items()}

    def eur_per_unit(ccy: str, day: date) -> Decimal:
        if ccy == "EUR":
            return D(1)
        b = _last_on_or_before(fx[ccy], fx_days[ccy], day)
        if b is None:
            b = fx[ccy][fx_days[ccy][0]]
        return D(1) / D(str(b.close))

    series = {s: _series(bars) for s, bars in data.items()}
    sdays = {s: sorted(ser) for s, ser in series.items()}
    asset_class = {a.symbol: a.asset_class for a in cfg.assets}
    calendar = sorted({d for bars in data.values() for d in (b.day for b in bars) if cfg.start <= d <= cfg.end})
    if not calendar:
        raise ValueError("No hi ha dades històriques per al període")

    sim = _Sim(cash=D(str(cfg.initial_cash_eur)))
    lot_step = {s: (D("0.00000001") if c == "crypto" else D(1)) for s, c in asset_class.items()}
    curve: list[dict[str, Any]] = []
    bench_start: Decimal | None = None
    bench_units = D(0)
    prev_equity = sim.cash
    next_decision = cfg.start
    decisions = 0
    llm_failures = 0

    def close_eur(sym: str, day: date) -> Decimal | None:
        b = _last_on_or_before(series[sym], sdays[sym], day)
        return D(str(b.close)) * eur_per_unit(currency[sym], day) if b else None

    def equity(day: date) -> Decimal:
        total = sim.cash
        for sym, p in sim.positions.items():
            v = close_eur(sym, day)
            total += p.qty * v if v is not None else p.cost_eur
        return total

    def sell(sym: str, day: date, price: Decimal, reason: str) -> None:
        p = sim.positions.pop(sym)
        fx_ = eur_per_unit(currency[sym], day)
        proceeds = p.qty * price * fx_ * (1 - fee)
        pnl = proceeds - p.cost_eur
        sim.cash += proceeds
        if pnl < 0:
            sim.losses[sym] = day
        sim.trades.append(Trade(day, sym, "sell", p.qty, price, reason, pnl))

    for i, day in enumerate(calendar):
        # 1) Execució d'ordres pendents (decidides el dia anterior) amb la barra d'avui.
        still: list[_Pending] = []
        for o in sim.pending:
            bar = series[o.symbol].get(day)
            if bar is None:
                still.append(o)
                continue
            op, lo, hi = D(str(bar.open)), D(str(bar.low)), D(str(bar.high))
            if o.side == "buy":
                price = op if op <= o.limit else (o.limit if lo <= o.limit else None)
                if price is None:
                    continue  # no executada: l'ordre caduca (ordre DAY)
                cost = o.qty * price * eur_per_unit(currency[o.symbol], day) * (1 + fee)
                if cost > sim.cash:
                    continue
                sim.cash -= cost
                prev = sim.positions.get(o.symbol)
                if prev:
                    prev.qty += o.qty
                    prev.cost_eur += cost
                    prev.stop, prev.target = o.stop or prev.stop, o.target or prev.target
                else:
                    sim.positions[o.symbol] = _Pos(o.qty, cost, o.stop, o.target)
                sim.trades.append(Trade(day, o.symbol, "buy", o.qty, price, "agent"))
            elif o.symbol in sim.positions:
                price = op if op >= o.limit else (o.limit if hi >= o.limit else None)
                if price is not None:
                    sell(o.symbol, day, price, "agent")
        sim.pending = still

        # 2) Stops i objectius amb el rang del dia.
        for sym in list(sim.positions):
            bar = series[sym].get(day)
            p = sim.positions[sym]
            if bar is None:
                continue
            op, lo, hi = D(str(bar.open)), D(str(bar.low)), D(str(bar.high))
            if p.stop is not None and lo <= p.stop:
                sell(sym, day, min(op, p.stop) * (1 - slip), "stop")
            elif p.target is not None and hi >= p.target:
                sell(sym, day, max(op, p.target), "target")

        # 3) Valoració i benchmark.
        eq = equity(day)
        sim.peak = max(sim.peak, eq)
        bbar = _last_on_or_before(bench_series, bench_days, day) if bench else None
        bench_value = None
        if bbar is not None:
            bpx = D(str(bbar.close)) * eur_per_unit(bench_ccy, day)
            if bench_start is None:
                bench_start = bpx
                bench_units = D(str(cfg.initial_cash_eur)) / bpx
            bench_value = float(bench_units * bpx)
        curve.append({"date": day.isoformat(), "equity": float(eq), "benchmark": bench_value})

        # 4) Drawdown.
        dd = float((sim.peak - eq) / sim.peak * 100) if sim.peak > 0 else 0.0
        if sim.halted_on is None and dd >= cfg.limits.max_drawdown_pct:
            sim.halted_on = day

        # 5) Decisions (al tancament) si toca.
        if day >= next_decision and sim.halted_on is None and i < len(calendar) - 1:
            next_decision = day + timedelta(days=cfg.step_days)
            trades_today = 0
            for sym in data:
                hist = [b for b in data[sym] if b.day <= day]
                if len(hist) < 50 or hist[-1].day != day:
                    continue
                pos = sim.positions.get(sym)
                last = D(str(hist[-1].close))
                fx_ = eur_per_unit(currency[sym], day)
                pos_info = None
                if pos:
                    value = pos.qty * last * fx_
                    pos_info = {
                        "pnl_pct": round(float((value / pos.cost_eur - 1) * 100), 2) if pos.cost_eur else None,
                        "dies_oberta": None,
                    }
                decisions += 1
                try:
                    dec = decider(sym, asset_class[sym], hist, pos_info)
                except Exception as exc:
                    log.warning("Backtest: error decidint %s: %s", sym, exc)
                    dec = None
                if dec is None:
                    llm_failures += 1
                    continue
                crypto_value = sum(
                    (p.qty * (close_eur(s, day) or D(0)) for s, p in sim.positions.items() if asset_class[s] == "crypto"),
                    D(0),
                )
                view = PortfolioView(
                    equity_eur=eq,
                    cash_eur=sim.cash - sum((o.qty * o.limit * eur_per_unit(currency[o.symbol], day) for o in sim.pending if o.side == "buy"), D(0)),
                    position_values_eur={s: p.qty * (close_eur(s, day) or D(0)) for s, p in sim.positions.items()},
                    position_qty={s: p.qty for s, p in sim.positions.items()},
                    crypto_value_eur=crypto_value,
                    day_start_equity_eur=prev_equity,
                    peak_equity_eur=sim.peak,
                    trades_today=trades_today,
                )
                recent_loss = sym in sim.losses and (day - sim.losses[sym]).days <= 61
                v = risk.evaluate(
                    Proposal(
                        symbol=sym, asset_class=asset_class[sym],  # type: ignore[arg-type]
                        action=dec.action, confidence=dec.confidence, size_pct=dec.position_size_pct,
                        stop_loss_pct=dec.stop_loss_pct, target_pct=dec.target_pct, price=last,
                        eur_per_unit=fx_, lot_step=lot_step[sym],
                    ),
                    view,
                    recent_realized_loss=recent_loss,
                )
                if v.approved and v.side and v.limit_price:
                    sim.pending.append(
                        _Pending(sym, asset_class[sym], v.side, v.qty, v.limit_price, v.stop_price, v.target_price)
                    )
                    trades_today += 1
        prev_equity = eq
        if progress:
            progress((i + 1) / len(calendar))

    cutoff = cfg.knowledge_cutoff
    result: dict[str, Any] = {
        "strategy": cfg.strategy,
        "benchmark": BENCHMARK,
        "currency": "EUR",
        "knowledge_cutoff": cutoff.isoformat() if cutoff else None,
        "halted_on": sim.halted_on.isoformat() if sim.halted_on else None,
        "decisions": decisions,
        "decisions_without_answer": llm_failures,
        "trades": [
            {
                "date": t.day.isoformat(), "symbol": t.symbol, "side": t.side, "qty": str(t.qty),
                "price": str(t.price.quantize(D("0.0001"))), "reason": t.reason,
                "pnl_eur": str(t.pnl_eur.quantize(D("0.01"))) if t.pnl_eur is not None else None,
            }
            for t in sim.trades
        ],
        "curve": curve,
        "metrics": {
            "strategy": {"all": _period(curve, "equity", None, None)},
            "benchmark": {"all": _period([c for c in curve if c["benchmark"] is not None], "benchmark", None, None)},
        },
    }
    closed = [t for t in sim.trades if t.pnl_eur is not None]
    result["metrics"]["strategy"]["all"]["trades"] = len(closed)
    result["metrics"]["strategy"]["all"]["win_rate_pct"] = (
        round(sum(1 for t in closed if t.pnl_eur and t.pnl_eur > 0) / len(closed) * 100, 1) if closed else None
    )
    if cutoff:
        bcurve = [c for c in curve if c["benchmark"] is not None]
        for key, src, name in (("strategy", curve, "equity"), ("benchmark", bcurve, "benchmark")):
            result["metrics"][key]["before_cutoff"] = _period(src, name, None, cutoff)
            result["metrics"][key]["after_cutoff"] = _period(src, name, cutoff, None)
    result["notes"] = [
        "Resultats simulats: no garanteixen rendiments futurs.",
        "Ordres executades l'endemà de la decisió, amb comissions i lliscament estimats.",
        "Abans del tall de coneixement del model, el resultat pot estar contaminat perquè el model "
        "podria conèixer l'evolució dels mercats; només el tram posterior és fora de mostra.",
    ]
    if cfg.strategy == "agents":
        result["notes"].append("Només s'ha fet servir l'anàlisi tècnica (sense notícies ni fonaments històrics).")
    return result


# ---------------------------------------------------------------- execució en segon pla


class BacktestService:
    """Desa i executa backtests en un fil de fons (un alhora)."""

    def __init__(self, session_factory: Any, market: MarketData, pipeline: AgentPipeline, model_name: str | None,
                 knowledge_cutoff: date | None):
        from concurrent.futures import ThreadPoolExecutor

        self.sf = session_factory
        self.market = market
        self.pipeline = pipeline
        self.model_name = model_name
        self.knowledge_cutoff = knowledge_cutoff
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="backtest")
        self.last_future: Any = None

    def start(self, cfg: BacktestConfig) -> int:
        from inversio.models import BacktestRun

        if cfg.knowledge_cutoff is None:
            cfg = cfg.model_copy(update={"knowledge_cutoff": self.knowledge_cutoff})
        with self.sf.begin() as s:
            run = BacktestRun(status="running", progress=0.0, model=self.model_name if cfg.strategy == "agents" else None,
                              config=cfg.model_dump(mode="json"))
            s.add(run)
            s.flush()
            run_id = run.id
        self.last_future = self.executor.submit(self._run, run_id, cfg)
        return run_id

    def _set(self, run_id: int, **fields: Any) -> None:
        from inversio.models import BacktestRun

        with self.sf.begin() as s:
            run = s.get(BacktestRun, run_id)
            if run is not None:
                for k, v in fields.items():
                    setattr(run, k, v)

    def _run(self, run_id: int, cfg: BacktestConfig) -> None:
        decider = sma_strategy if cfg.strategy == "sma" else agents_strategy(self.pipeline, cfg.anonymize)
        last = [0.0]

        def progress(p: float) -> None:
            if p - last[0] >= 0.05:
                last[0] = p
                self._set(run_id, progress=round(p, 4))

        try:
            result = run_backtest(cfg, self.market, decider, progress)
            self._set(run_id, status="done", progress=1.0, result=result, finished_at=datetime.now(UTC))
        except Exception as exc:
            log.exception("Error al backtest %s", run_id)
            self._set(run_id, status="error", error=str(exc), finished_at=datetime.now(UTC))
