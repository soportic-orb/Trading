from decimal import Decimal

from inversio.risk import PortfolioView, Proposal, RiskLimits, RiskManager, loosened_fields


def view(**kw) -> PortfolioView:  # type: ignore[no-untyped-def]
    base = dict(
        equity_eur=Decimal("10000"),
        cash_eur=Decimal("10000"),
        position_values_eur={},
        position_qty={},
        crypto_value_eur=Decimal(0),
        day_start_equity_eur=Decimal("10000"),
        peak_equity_eur=Decimal("10000"),
        trades_today=0,
    )
    base.update(kw)
    return PortfolioView(**base)  # type: ignore[arg-type]


def prop(**kw) -> Proposal:  # type: ignore[no-untyped-def]
    base = dict(
        symbol="AAPL", asset_class="stock", action="buy", confidence=0.8, size_pct=8.0, stop_loss_pct=5.0,
        target_pct=10.0, price=Decimal("100"), eur_per_unit=Decimal("1"), lot_step=Decimal("1"),
    )
    base.update(kw)
    return Proposal(**base)  # type: ignore[arg-type]


rm = RiskManager(RiskLimits(), slippage=Decimal("0.002"))


def test_buy_approved_with_limit_and_stop() -> None:
    v = rm.evaluate(prop(), view())
    assert v.approved and v.side == "buy"
    assert v.limit_price == Decimal("100.2000")
    assert v.stop_price == Decimal("95.0000")
    assert v.target_price == Decimal("110.0000")
    assert v.qty * v.limit_price <= Decimal("800")


def test_position_capped_at_10_pct() -> None:
    v = rm.evaluate(prop(size_pct=50), view())
    assert v.approved
    assert v.qty * v.limit_price <= Decimal("1000")
    assert any("10.0 %" in r for r in v.reasons)


def test_existing_position_counts_towards_cap() -> None:
    v = rm.evaluate(prop(size_pct=10), view(position_values_eur={"AAPL": Decimal("990")}))
    assert not v.approved  # només queden 10 € < mínim de 50 €


def test_low_confidence_rejected() -> None:
    assert not rm.evaluate(prop(confidence=0.59), view()).approved


def test_max_trades_per_day() -> None:
    assert not rm.evaluate(prop(), view(trades_today=5)).approved


def test_daily_loss_blocks_buys_but_not_sells() -> None:
    v = view(equity_eur=Decimal("9790"), day_start_equity_eur=Decimal("10000"), position_qty={"AAPL": Decimal(3)})
    assert not rm.evaluate(prop(), v).approved
    s = rm.evaluate(prop(action="sell"), v)
    assert s.approved and s.side == "sell" and s.qty == 3


def test_drawdown_halts() -> None:
    v = rm.evaluate(prop(), view(equity_eur=Decimal("8999"), peak_equity_eur=Decimal("10000")))
    assert not v.approved and v.halt_bot


def test_stop_loss_default_and_cap() -> None:
    assert rm.evaluate(prop(stop_loss_pct=None), view()).stop_price == Decimal("95.0000")
    v = rm.evaluate(prop(stop_loss_pct=25), view())
    assert v.approved and v.stop_price == Decimal("90.0000")


def test_crypto_cap_30_pct() -> None:
    p = prop(symbol="BTC/EUR", asset_class="crypto", price=Decimal("50000"), lot_step=Decimal("0.00000001"), size_pct=10)
    v = rm.evaluate(p, view(crypto_value_eur=Decimal("2950")))
    assert not v.approved  # només queden 50 € abans del marge de comissions → sota el mínim
    v2 = rm.evaluate(p, view(crypto_value_eur=Decimal("2500")))
    assert v2.approved and v2.qty * v2.limit_price <= Decimal("500")


def test_cash_limit_no_leverage() -> None:
    v = rm.evaluate(prop(), view(cash_eur=Decimal("300")))
    assert v.approved and v.qty * v.limit_price <= Decimal("300")


def test_min_order() -> None:
    assert not rm.evaluate(prop(price=Decimal("100")), view(cash_eur=Decimal("40"))).approved


def test_no_short_selling() -> None:
    assert not rm.evaluate(prop(action="sell"), view()).approved


def test_wash_sale_rebuy_blocked_for_stocks_only() -> None:
    assert not rm.evaluate(prop(), view(), recent_realized_loss=True).approved
    p = prop(symbol="BTC/EUR", asset_class="crypto", price=Decimal("50000"), lot_step=Decimal("0.00000001"))
    assert rm.evaluate(p, view(), recent_realized_loss=True).approved


def test_hold_never_orders() -> None:
    assert not rm.evaluate(prop(action="hold"), view()).approved


def test_usd_conversion() -> None:
    v = rm.evaluate(prop(eur_per_unit=Decimal("0.9"), size_pct=9), view())
    assert v.qty * v.limit_price * Decimal("0.9") <= Decimal("900")


def test_loosened_fields() -> None:
    old = RiskLimits()
    assert loosened_fields(old, RiskLimits(max_position_pct=5, min_confidence=0.7)) == []
    assert set(loosened_fields(old, RiskLimits(max_position_pct=20, min_confidence=0.5))) == {
        "max_position_pct",
        "min_confidence",
    }
    assert loosened_fields(old, RiskLimits(avoid_wash_sale=False)) == ["avoid_wash_sale"]
