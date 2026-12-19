from datetime import UTC, datetime
from decimal import Decimal

import pytest

from inversio.models import EquitySnapshot
from inversio.tax.fifo import (
    InsufficientLotsError,
    has_recent_realized_loss,
    record_acquisition,
    record_crypto_swap,
    record_disposal,
)
from inversio.tax.report import build_annual_report, savings_tax

D = Decimal


def dt(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 12, tzinfo=UTC)


def test_fifo_order_and_fees(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 1, 1), qty=D(10), cost_eur=D("1005"))
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 3, 1), qty=D(10), cost_eur=D("1505"))
    d = record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2025, 6, 1), qty=D(15), proceeds_eur=D("1995"))
    # FIFO: 10 del primer lot (1005) + 5 del segon (752,5)
    assert d.cost_eur == D("1757.5")
    assert d.gain_eur == D("237.5")
    assert d.computable_eur == D("237.5")
    assert len(d.matches) == 2


def test_insufficient_lots(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 1, 1), qty=D(1), cost_eur=D(100))
    with pytest.raises(InsufficientLotsError):
        record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2025, 2, 1), qty=D(2), proceeds_eur=D(10))


def test_two_month_rule_repurchase_before(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 1, 1), qty=D(10), cost_eur=D(1000))
    lot2 = record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 2, 15), qty=D(10), cost_eur=D(900))
    d = record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2025, 3, 1), qty=D(10), proceeds_eur=D(800))
    assert d.gain_eur == D(-200)
    assert d.blocked_loss_eur == D(200)
    assert d.computable_eur == 0
    assert lot2.deferred_loss_eur == D(200)

    # En vendre els valors recomprats, s'allibera la pèrdua.
    d2 = record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2025, 7, 1), qty=D(10), proceeds_eur=D(950))
    assert d2.gain_eur == D(50)
    assert d2.released_loss_eur == D(200)
    assert d2.computable_eur == D(-150)


def test_two_month_rule_repurchase_after(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 1, 1), qty=D(10), cost_eur=D(1000))
    d = record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2025, 3, 1), qty=D(10), proceeds_eur=D(700))
    assert d.computable_eur == D(-300)
    assert has_recent_realized_loss(session, "AAPL", dt(2025, 4, 1))
    lot = record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 4, 1), qty=D(4), cost_eur=D(280))
    # Només es bloqueja la part proporcional a les 4 accions recomprades.
    assert d.blocked_loss_eur == D(120)
    assert d.computable_eur == D(-180)
    assert lot.deferred_loss_eur == D(120)
    # Una compra fora del termini no bloqueja res.
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2025, 6, 1), qty=D(6), cost_eur=D(420))
    assert d.blocked_loss_eur == D(120)
    assert not has_recent_realized_loss(session, "AAPL", dt(2025, 6, 1))


def test_crypto_only_warns(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="BTC/EUR", asset_class="crypto", at=dt(2025, 1, 1), qty=D(1), cost_eur=D(50000))
    d = record_disposal(session, symbol="BTC/EUR", asset_class="crypto", at=dt(2025, 2, 1), qty=D(1), proceeds_eur=D(40000))
    record_acquisition(session, symbol="BTC/EUR", asset_class="crypto", at=dt(2025, 2, 10), qty=D(1), cost_eur=D(41000))
    assert d.wash_warning
    assert d.blocked_loss_eur == 0
    assert d.computable_eur == D(-10000)


def test_crypto_swap(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="ETH", asset_class="crypto", at=dt(2025, 1, 1), qty=D(2), cost_eur=D(4000))
    d, lot = record_crypto_swap(
        session, sold_symbol="ETH", sold_qty=D(2), bought_symbol="SOL", bought_qty=D(30), value_eur=D(5000),
        fee_eur=D(10), at=dt(2025, 5, 1),
    )
    assert d.kind == "swap" and d.gain_eur == D(990)
    assert lot.cost_eur == D(5000)


def test_savings_tax_brackets() -> None:
    assert savings_tax(D(0)) == 0
    assert savings_tax(D(6000)) == D(1140)
    assert savings_tax(D(10000)) == D(1140) + D(840)
    # 6000·19 % + 44000·21 % + 150000·23 % + 100000·27 % + 100000·30 %
    assert savings_tax(D(400000)) == D(1140) + D(9240) + D(34500) + D(27000) + D(30000)


def test_annual_report_and_carryforward(session) -> None:  # type: ignore[no-untyped-def]
    # 2024: pèrdua de 1000 en accions
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2024, 1, 1), qty=D(10), cost_eur=D(2000))
    record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2024, 6, 1), qty=D(10), proceeds_eur=D(1000))
    # 2025: guany de 3000 en cripto i 500 en accions
    record_acquisition(session, symbol="BTC/EUR", asset_class="crypto", at=dt(2025, 1, 1), qty=D(1), cost_eur=D(40000))
    record_disposal(session, symbol="BTC/EUR", asset_class="crypto", at=dt(2025, 5, 1), qty=D(1), proceeds_eur=D(43000))
    record_acquisition(session, symbol="MSFT", asset_class="stock", at=dt(2025, 1, 1), qty=D(1), cost_eur=D(300))
    record_disposal(session, symbol="MSFT", asset_class="stock", at=dt(2025, 9, 1), qty=D(1), proceeds_eur=D(800))
    session.add(EquitySnapshot(
        taken_at=dt(2025, 12, 31), equity_eur=D(70000), cash_eur=D(5000), stock_value_eur=D(10000),
        crypto_value_eur=D(55000),
    ))
    session.flush()

    r24 = build_annual_report(session, 2024)
    assert r24["summary"]["losses_to_carry_forward_eur"] == "1000.00"
    assert r24["summary"]["tax_estimate_eur"] == "0.00"

    r = build_annual_report(session, 2025)
    assert r["crypto"]["net_eur"] == "3000.00"
    assert r["stocks"]["net_eur"] == "500.00"
    assert r["summary"]["pending_losses_previous_years_eur"] == "1000.00"
    assert r["summary"]["savings_base_estimate_eur"] == "2500.00"
    assert r["summary"]["tax_estimate_eur"] == "475.00"
    assert r["foreign_assets"]["model_721_alert"] is True
    assert r["foreign_assets"]["model_720_alert"] is False
    assert "NO constitueix" in r["disclaimer"]


def test_losses_expire_after_four_years(session) -> None:  # type: ignore[no-untyped-def]
    record_acquisition(session, symbol="AAPL", asset_class="stock", at=dt(2020, 1, 1), qty=D(1), cost_eur=D(1000))
    record_disposal(session, symbol="AAPL", asset_class="stock", at=dt(2020, 6, 1), qty=D(1), proceeds_eur=D(500))
    record_acquisition(session, symbol="MSFT", asset_class="stock", at=dt(2025, 1, 1), qty=D(1), cost_eur=D(100))
    record_disposal(session, symbol="MSFT", asset_class="stock", at=dt(2025, 6, 1), qty=D(1), proceeds_eur=D(300))
    r = build_annual_report(session, 2025)
    assert r["summary"]["pending_losses_previous_years_eur"] == "0.00"
    r24 = build_annual_report(session, 2024)
    assert r24["summary"]["pending_losses_previous_years_eur"] == "500.00"
