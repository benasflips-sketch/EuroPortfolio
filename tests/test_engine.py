from datetime import date
from decimal import Decimal

import pytest

from backend.app.engine import analyze, validate_ledger, xirr

D = Decimal


def event(kind, day="2026-03-02", **fields):
    defaults = {"ticker": "EXM", "exchange": "XAMS"} if kind in {"buy", "sell", "split", "dividend"} else {}
    return {"type": kind, "date": day, "currency": "EUR", **defaults, **fields}


def quote(day, value, currency="EUR", ticker="EXM", source="manual"):
    return {"ticker": ticker, "exchange": "XAMS", "date": day, "currency": currency,
            "price": str(value), "source": source}


def rate(day, value, currency="USD", source="manual"):
    return {"date": day, "currency": currency, "rate": str(value), "source": source}


def report(rows, quotes=(), rates=(), *, day="2026-03-03", **settings):
    validate_ledger(rows)
    return analyze(rows, quotes, rates, settings, as_of=day)


def test_user_fx_example_preserves_original_execution_rate_and_reconciles_attribution():
    execution = "0.90909090909090909091"
    rows = [
        event("deposit", currency="USD", amount="1000", fx_rate=execution),
        event("buy", currency="USD", quantity="10", price="100", fx_rate=execution),
    ]
    prices = [quote("2026-03-03", 120, "USD")]
    rates = [rate("2026-03-02", "0.90"), rate("2026-03-03", "0.83333333333333333333")]
    portfolio = report(rows, prices, rates)
    position = portfolio["holdings"][0]
    assert position["cost_basis"].quantize(D("0.01")) == D("909.09")
    assert position["value"].quantize(D("0.01")) == D("1000.00")
    assert position["unrealized"].quantize(D("0.01")) == D("90.91")
    assert position["asset_effect"].quantize(D("0.01")) == D("181.82")
    assert position["fx_effect"].quantize(D("0.01")) == D("-90.91")
    assert position["asset_effect"] + position["fx_effect"] == position["unrealized"]
    assert portfolio["summary"]["total_return_pct"].quantize(D("0.0001")) == D("0.1000")
    in_dollars = report(rows, prices, rates, base_currency="USD")
    assert in_dollars["holdings"][0]["cost_basis"] == D("1000")
    assert in_dollars["holdings"][0]["fx_effect"] == D("0")


@pytest.mark.parametrize("basis, remaining, realized", [("fifo", "25.5", "20.5"), ("average", "21", "16")])
def test_partial_fractional_sale_capitalizes_buy_fee_and_reduces_proceeds(basis, remaining, realized):
    rows = [
        event("deposit", amount="100"),
        event("buy", quantity="2", price="10", fee="2"),
        event("buy", quantity="1", price="20"),
        event("sell", "2026-03-03", quantity="1.5", price="25", fee="0.5"),
    ]
    result = report(rows, [quote("2026-03-02", 20), quote("2026-03-03", 25)], cost_basis=basis)
    position = result["holdings"][0]
    assert position["quantity"] == D("1.5")
    assert position["cost_basis"] == D(remaining)
    assert position["realized"] == D(realized)
    assert position["value"] == D("37.5")
    assert result["summary"]["cash"] == D("95")
    assert result["summary"]["fees"] == D("2.5")
    assert result["summary"]["value"] == D("132.5")


def test_weighted_average_closes_completely_after_repeating_fractions():
    rows = [
        event("buy", quantity="1", price="10"),
        event("buy", quantity="2", price="10"),
        event("buy", quantity="6", price="10"),
        event("sell", quantity="2", price="10"),
        event("sell", quantity="7", price="10"),
    ]
    result = report(rows, cost_basis="average")
    assert result["holdings"] == []
    assert result["asset_performance"][0]["cost_basis"] == D(0)
    assert result["asset_performance"][0]["quantity"] == D(0)
    assert result["summary"]["realized"] == D(0)


def test_split_preserves_basis_and_disallows_reusing_a_pre_split_close():
    rows = [
        event("deposit", amount="100"),
        event("buy", quantity="1.5", price="20"),
        event("split", "2026-03-03", quantity="4"),
    ]
    before_split_quote = report(rows, [quote("2026-03-02", 20)])
    position = before_split_quote["holdings"][0]
    assert position["quantity"] == D(6)
    assert position["cost_basis"] == D(30)
    assert position["average_price"] == D(5)
    assert position["price"] is None
    assert before_split_quote["history"][-1]["value"] is None
    with_split_quote = report(rows, [quote("2026-03-02", 20), quote("2026-03-03", 5)])
    assert with_split_quote["summary"]["total_return"] == D(0)


def test_dividends_withholding_and_fees_affect_ledger_once_and_estimates_do_not():
    rows = [
        event("deposit", amount="100"),
        event("buy", quantity="1", price="10", fee="1"),
        event("dividend", "2026-03-03", amount="7", tax="2", fee="1", id="confirmed"),
        event("fee", "2026-03-03", amount="2"),
        event("dividend", "2026-03-04", amount="100", status="estimated", id="estimate"),
    ]
    result = report(rows, [quote("2026-03-02", 10), quote("2026-03-03", 10)])
    assert result["summary"]["cash"] == D(91)
    assert result["summary"]["total_return"] == D(1)
    assert result["summary"]["dividends"] == D(4)
    assert result["summary"]["fees"] == D(4)
    assert result["summary"]["standalone_fees"] == D(2)
    assert result["dividends"]["monthly"] == [{"name": "2026-03", "gross": D(7), "tax": D(2),
                                               "fee": D(1), "net": D(4)}]
    assert [row["status"] for row in result["dividends"]["entries"]] == ["estimated", "confirmed"]


def test_oversell_checks_same_day_order_and_exchange_identity():
    buy = event("buy", quantity="1.25", price="10")
    sell = event("sell", quantity="1.25", price="10")
    validate_ledger([buy, sell])
    with pytest.raises(ValueError, match="exceeds holdings"):
        validate_ledger([sell, buy])
    with pytest.raises(ValueError, match="exceeds holdings"):
        validate_ledger([buy, {**sell, "exchange": "XLON"}])
    with pytest.raises(ValueError, match="exceeds holdings"):
        validate_ledger([buy, {**sell, "quantity": "1.25001"}])


def test_historical_gap_stays_missing_even_when_current_snapshot_has_a_stale_price():
    rows = [
        event("deposit", "2026-03-06", amount="100"),
        event("buy", "2026-03-06", quantity="1", price="100"),
    ]
    result = report(rows, [quote("2026-03-06", 100), quote("2026-03-10", 123)], day="2026-03-09")
    assert [row["value"] for row in result["history"]] == [D(100), D(100), D(100), None]
    assert result["summary"]["value"] == D(100)
    assert result["summary"]["daily_change"] is None
    assert result["summary"]["xirr"] is None
    assert result["holdings"][0]["price_stale"] is True


def test_manual_rate_wins_on_same_date_and_gaps_are_reported_separately():
    rows = [event("buy", currency="USD", quantity="2", price="10")]
    result = report(rows, [quote("2026-03-03", 12, "USD")], [
        rate("2026-03-03", "0.91", source="manual"),
        rate("2026-03-03", "0.88", source="ecb"),
    ])
    position = result["holdings"][0]
    assert position["price"] == D(12)
    assert position["value"] == D("21.84")
    assert position["cost_basis"] is None
    assert result["summary"]["unrealized"] is None
    assert "EXM acquisition exchange rate" in result["summary"]["missing"]
    absent = report(rows, [quote("2026-03-03", 12, "USD")])
    assert absent["holdings"][0]["value"] is None
    assert "USD/EUR exchange rate" in absent["summary"]["missing"]


def test_flow_adjusted_time_weighted_return_and_matched_benchmark_comparison():
    rows = [
        event("deposit", amount="100"),
        event("buy", quantity="1", price="100"),
        event("deposit", "2026-03-03", amount="200"),
    ]
    prices = [quote("2026-03-02", 100), quote("2026-03-03", 110),
              quote("2026-03-03", 50, ticker="IDX"),
              quote("2026-03-04", 100), quote("2026-03-04", 55, ticker="IDX")]
    result = report(rows, prices, day="2026-03-04", benchmark_ticker="IDX", benchmark_exchange="XAMS")
    monday, tuesday, wednesday = result["history"]
    assert monday["performance"] == D(0)
    assert tuesday["performance"] == D("0.1")
    assert tuesday["benchmark"] == D(0)
    assert tuesday["benchmark_portfolio"] == D(0)
    assert result["benchmark_start"] == date(2026, 3, 3)
    assert wednesday["benchmark"] == D("0.1")
    assert wednesday["benchmark_portfolio"].quantize(D("0.000001")) == D("-0.032258")
    assert wednesday["drawdown"] == wednesday["benchmark_portfolio"]


def test_xirr_returns_dated_annual_yield_and_rejects_ambiguous_or_inadequate_cash_flows():
    assert xirr([("2025-01-01", D(-100)), ("2026-01-01", D(110))]).quantize(D("0.00001")) == D("0.10")
    assert xirr([("2025-01-01", D(-100)), ("2025-01-01", D(110))]) is None
    assert xirr([("2025-01-01", D(-100)), ("2026-01-01", D(2300)), ("2027-01-01", D(-8000))]) is None
    dates = ["2025-01-01", "2026-01-01", "2027-01-01", "2028-01-01"]
    assert xirr(zip(dates, [-100, 430, -592, 264])) is None  # Roots at 10%, 20%, and 100%.
    assert xirr(zip(dates, [-100, 30, -40, 160])) > D(0)


def test_cash_foreign_exchange_gain_is_separate_from_asset_profit():
    result = report([event("deposit", currency="USD", amount="100", fx_rate="0.80")],
                    rates=[rate("2026-03-02", "0.80"), rate("2026-03-03", "0.90")])
    summary = result["summary"]
    assert summary["total_return"] == D(10)
    assert summary["asset_effect"] == D(0)
    assert summary["fx_effect"] == D(10)
    assert summary["cash_fx_effect"] == D(10)
    assert summary["cash_breakdown"][0]["balance"] == D(100)
    assert result["allocation"]["currency"] == [{"name": "USD", "value": D(90), "weight": D(1)}]


def test_empty_portfolio_returns_zero_balances_and_unavailable_returns():
    result = report([])
    assert result["summary"]["value"] == 0
    assert result["summary"]["total_return_pct"] is None
    assert result["summary"]["twr"] is None
    assert result["summary"]["xirr"] is None
    assert not result["history"]


def test_fifo_uses_each_original_exchange_rate_across_partial_lot_disposal():
    rows = [
        event("deposit", currency="USD", amount="2000", fx_rate="0.80"),
        event("buy", currency="USD", quantity="10", price="100", fee="10", fx_rate="0.80"),
        event("buy", "2026-03-03", currency="USD", quantity="5", price="105", fx_rate="0.90"),
        event("sell", "2026-03-04", currency="USD", quantity="12", price="120", fee="5", fx_rate="0.85"),
    ]
    prices = [
        quote("2026-03-02", "100", "USD"),
        quote("2026-03-03", "105", "USD"),
        quote("2026-03-04", "115", "USD"),
    ]
    rates = [
        rate("2026-03-02", "0.80"),
        rate("2026-03-03", "0.90"),
        rate("2026-03-04", "0.83"),
    ]
    result = report(rows, prices, rates, day="2026-03-04")
    summary = result["summary"]
    position = result["holdings"][0]
    assert position["quantity"] == D(3)
    assert position["cost_basis"] == D("283.50")
    assert position["realized"] == D("222.75")
    assert position["unrealized"] == D("2.85")
    assert position["asset_effect"] + position["fx_effect"] == position["total_return"]
    assert summary["asset_effect"] + summary["fx_effect"] == summary["total_return"]
