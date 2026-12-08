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
    pnl = result["pnl"]
    assert pnl["net_pnl_before_fx"] == pnl["net_pnl_before_fx_pct"] == D(0)
    assert pnl["net_pnl"] == pnl["cash_fx_pnl"] == D(10)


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


def test_reference_lot_reports_gross_price_fx_and_returns_separately():
    purchase_fx = "0.95238095238095238095"
    lots = [
        event("deposit", currency="USD", amount="100", fx_rate=purchase_fx),
        event("buy", currency="USD", quantity="1", price="100", fx_rate=purchase_fx,
              fx_date="2026-03-02", fx_source="execution", id="reference-lot"),
    ]
    result = report(lots, [quote("2026-03-03", 110, "USD")], [
        rate("2026-03-02", purchase_fx),
        rate("2026-03-03", "0.86956521739130434783", source="ecb"),
    ])
    position = result["holdings"][0]
    lot = position["lots"][0]
    assert lot["id"] == "reference-lot"
    assert lot["date"] == lot["acquisition_fx_date"] == date(2026, 3, 2)
    assert lot["acquisition_fx_source"] == "execution"
    assert lot["current_fx_date"] == date(2026, 3, 3)
    assert lot["current_fx_source"] == "ecb"
    expected_amounts = {
        "gross_cost": "95.24", "value": "95.65", "asset_pnl": "9.52", "currency_pnl": "-9.11",
        "gross_pnl": "0.41", "net_pnl": "0.41", "acquisition_fx_rate": "1.05", "current_fx_rate": "1.15",
    }
    for field, expected in expected_amounts.items():
        assert lot[field].quantize(D("0.01")) == position[field].quantize(D("0.01")) == D(expected)
    assert lot["gross_return_pct"].quantize(D("0.0001")) == D("0.0043")
    assert lot["base_return_pct"].quantize(D("0.0001")) == D("0.0043")
    assert lot["local_return_pct"] == D("0.10")
    assert lot["asset_pnl"] + lot["currency_pnl"] == lot["gross_pnl"] == lot["value"] - lot["gross_cost"]
    assert result["pnl"]["asset_pnl"] == result["history"][-1]["asset_pnl"] == lot["asset_pnl"]
    assert result["pnl"]["currency_pnl"] == result["history"][-1]["currency_pnl"] == lot["currency_pnl"]


@pytest.mark.parametrize(
    "local, price, old_rate, current_rate, asset, currency",
    [
        ("USD", "110", "0.8", "0.7", "8", "-11"),
        ("USD", "90", "0.8", "0.9", "-8", "9"),
        ("USD", "100", "0.8", "0.9", "0", "10"),
        ("USD", "120", "0.8", "0.8", "16", "0"),
        ("EUR", "120", "1", "1", "20", "0"),
    ],
)
def test_attribution_distinguishes_price_and_fx_for_either_direction(local, price, old_rate, current_rate, asset, currency):
    rows = [
        event("deposit", currency=local, amount="100", fx_rate=old_rate),
        event("buy", currency=local, quantity="1", price="100", fx_rate=old_rate),
    ]
    value = report(rows, [quote("2026-03-03", price, local)], [rate("2026-03-03", current_rate, local)])
    lot = value["holdings"][0]["lots"][0]
    assert lot["asset_pnl"] == D(asset)
    assert lot["currency_pnl"] == D(currency)
    assert lot["gross_pnl"] == D(asset) + D(currency) == value["pnl"]["net_pnl"]
    if local == "EUR":
        assert lot["current_fx_source"] == "identity"
        assert lot["acquisition_fx_rate"] == lot["current_fx_rate"] == D(1)


def test_fifo_attribution_separates_commissions_dividends_and_cash_valuation():
    rows = [
        event("deposit", currency="USD", amount="400", fx_rate="0.80"),
        event("buy", currency="USD", quantity="2", price="100", fee="4", fx_rate="0.80", id="old"),
        event("buy", "2026-03-03", currency="USD", quantity="1", price="120", fee="2", fx_rate="0.90", id="new"),
        event("sell", "2026-03-04", currency="USD", quantity="1.5", price="130", fee="3", fx_rate="0.85"),
        event("dividend", "2026-03-04", currency="USD", amount="10", tax="1", fee="1", fx_rate="0.90"),
        event("dividend", "2026-03-04", currency="USD", amount="100", status="estimated", fx_rate="0.90"),
        event("fee", "2026-03-04", amount="1.2"),
        event("deposit", "2026-03-04", amount="20"),
        event("withdrawal", "2026-03-04", amount="9"),
    ]
    prices = [
        quote("2026-03-02", 100, "USD"), quote("2026-03-03", 120, "USD"), quote("2026-03-04", 140, "USD"),
    ]
    rates = [rate("2026-03-02", "0.8"), rate("2026-03-03", "0.9"), rate("2026-03-04", "0.95")]
    value = report(rows, prices, rates, day="2026-03-04")
    position = value["holdings"][0]
    pnl = value["pnl"]
    assert [lot["id"] for lot in position["lots"]] == ["old", "new"]
    assert [lot["quantity"] for lot in position["lots"]] == [D("0.5"), D(1)]
    assert [lot["gross_cost"] for lot in position["lots"]] == [D(40), D(108)]
    assert [lot["fees"] for lot in position["lots"]] == [D("0.8"), D("1.8")]
    assert position["realized_asset_pnl"] == D(36)
    assert position["realized_currency_pnl"] == D("9.75")
    assert position["unrealized_asset_pnl"] == D(34)
    assert position["unrealized_currency_pnl"] == D("17.5")
    assert position["realized"] == pnl["realized_pnl"] == D("40.8")
    assert position["unrealized"] == pnl["unrealized_pnl"] == D("48.9")
    assert position["gross_pnl"] == D("97.25")
    assert position["fees"] == D("7.55")
    assert position["net_pnl"] == D("89.70")
    assert position["asset_pnl"] == pnl["asset_pnl"] == D(70)
    assert pnl["currency_pnl"] == position["currency_pnl"] + pnl["cash_fx_pnl"]
    assert pnl["dividends"] == D("8.1")
    assert pnl["fees"] == D("9.65")
    assert value["dividends"]["net"] == D("7.2")
    assert pnl["asset_pnl"] + pnl["currency_pnl"] == pnl["gross_pnl"]
    assert pnl["gross_pnl"] + pnl["dividends"] - pnl["fees"] == pnl["net_pnl"]
    assert pnl["net_pnl"] == value["summary"]["value"] - value["summary"]["net_contributions"]
    assert value["summary"]["net_contributions"] == D(331)
    assert position["realized_pnl_before_fx"] == pnl["realized_pnl_before_fx"] == D("31.05")
    assert position["unrealized_pnl_before_fx"] == pnl["unrealized_pnl_before_fx"] == D("31.4")
    assert position["net_pnl_before_fx"] == D("62.45")
    assert position["net_pnl_before_fx"] + position["currency_pnl"] == position["net_pnl"]
    assert pnl["net_pnl_before_fx"] == D("68.45")
    assert pnl["net_pnl_before_fx"] + pnl["currency_pnl"] == pnl["net_pnl"]
    assert pnl["net_pnl_before_fx_pct"].quantize(D("0.000001")) == (D("68.45") / D(331)).quantize(D("0.000001"))


def test_weighted_average_preserves_each_lot_and_commission_after_split_and_sale():
    rows = [
        event("buy", currency="USD", quantity="1", price="100", fee="2", fx_rate="0.8", id="a"),
        event("buy", currency="USD", quantity="3", price="110", fee="6", fx_rate="0.9", id="b"),
        event("split", "2026-03-03", currency="USD", quantity="2"),
        event("sell", "2026-03-04", currency="USD", quantity="2", price="60", fee="2", fx_rate="0.85"),
    ]
    value = report(rows, [quote("2026-03-04", 60, "USD")], [rate("2026-03-04", "0.85")],
                   day="2026-03-04", cost_basis="average")
    position = value["holdings"][0]
    first, second = position["lots"]
    assert (first["id"], first["purchase_price"], first["quantity"], first["gross_cost"], first["fees"]) == (
        "a", D(50), D("1.5"), D(60), D("1.2"),
    )
    assert (second["id"], second["purchase_price"], second["quantity"], second["gross_cost"], second["fees"]) == (
        "b", D(55), D("4.5"), D("222.75"), D("4.05"),
    )
    assert position["gross_cost"] == first["gross_cost"] + second["gross_cost"]
    assert position["unrealized_asset_pnl"] == first["asset_pnl"] + second["asset_pnl"]
    assert position["unrealized_currency_pnl"] == first["currency_pnl"] + second["currency_pnl"]
    assert position["net_pnl"] == position["realized"] + position["unrealized"]


def test_pence_and_pounds_keep_distinct_units_and_share_economic_exposure():
    rows = [
        event("deposit", currency="GBP", amount="100", fx_rate="0.9"),
        event("buy", currency="GBX", quantity="1", price="5000"),
    ]
    prices = [quote("2026-03-03", 55, "GBP")]
    rates = [rate("2026-03-02", "0.9", "GBP"), rate("2026-03-03", "0.95", "GBP")]
    value = report(rows, prices, rates)
    position = value["holdings"][0]
    lot = position["lots"][0]
    assert position["currency"] == "GBP"
    assert lot["currency"] == "GBX"
    assert lot["purchase_price"] == D(5000)
    assert lot["current_price"] == D(5500)
    assert lot["gross_cost"] == D(45)
    assert lot["value"] == D("52.25")
    assert lot["asset_pnl"] == D("4.5")
    assert lot["currency_pnl"] == D("2.75")
    assert [entry["name"] for entry in value["allocation"]["currency"]] == ["GBP"]
    assert value["summary"]["cash_breakdown"][0]["balance"] == D(50)
    assert value["pnl"]["cash_fx_pnl"] == D("2.5")
    assert value["pnl"]["currency_pnl"] == D("5.25")

    as_gbp = report(rows, [quote("2026-03-03", 5500, "GBX")], base_currency="GBP")
    position = as_gbp["holdings"][0]
    assert position["gross_cost"] == D(50)
    assert position["value"] == D(55)
    assert position["current_fx_rate"] == D(100)
    assert position["current_fx_source"] == "unit_conversion"
    assert position["asset_pnl"] == D(5)
    assert position["currency_pnl"] == D(0)


def test_weekend_cross_rate_uses_oldest_observation_and_never_uses_expired_fx():
    rows = [event("buy", "2026-03-05", currency="USD", quantity="1", price="100")]
    spot = [quote("2026-03-06", 120, "USD"), quote("2026-03-16", 130, "USD")]
    rates = [
        rate("2026-03-05", "0.8", "USD", source="ecb"),
        rate("2026-03-05", "1", "CHF", source="ecb"),
        rate("2026-03-06", "1.1", "CHF", source="manual"),
    ]
    value = report(rows, spot, rates, day="2026-03-08", base_currency="CHF")
    lot = value["holdings"][0]["lots"][0]
    assert lot["current_fx_date"] == date(2026, 3, 5)
    assert lot["current_fx_source"] == "ecb"
    assert lot["current_fx_stale"] is True
    assert lot["current_fx_rate"] == D("1.375")
    expired = report(rows, spot, rates, day="2026-03-16", base_currency="CHF")
    position = expired["holdings"][0]
    assert position["gross_cost"] == D(80)
    assert position["asset_pnl"] == D(24)
    assert position["current_fx_rate"] is None
    assert position["currency_pnl"] is None
    assert position["base_return_pct"] is None
    assert expired["pnl"]["net_pnl"] is None
    assert position["unrealized_pnl_before_fx"] == expired["pnl"]["net_pnl_before_fx"] == D(24)
    assert position["unrealized_return_before_fx_pct"] == D("0.30")
    assert "USD/CHF exchange rate" in expired["summary"]["missing"]


def test_missing_historical_fx_does_not_inherit_the_current_rate():
    rows = [event("buy", currency="USD", quantity="1", price="100")]
    value = report(rows, [quote("2026-03-03", 110, "USD")], [rate("2026-03-03", "0.9")])
    lot = value["holdings"][0]["lots"][0]
    assert lot["value"] == D(99)
    assert lot["local_return_pct"] == D("0.1")
    assert lot["acquisition_fx_rate"] is None
    assert lot["gross_cost"] is None
    assert lot["asset_pnl"] is None
    assert lot["currency_pnl"] is None
    assert lot["base_return_pct"] is None
    assert lot["net_pnl_before_fx"] is None
    assert lot["base_return_before_fx_pct"] is None
    assert "EXM acquisition exchange rate" in value["summary"]["missing"]


def test_price_gain_can_be_fx_adjusted_loss_across_portfolio_holding_and_lot():
    rows = [
        event("deposit", currency="USD", amount="100", fx_rate="1"),
        event("buy", currency="USD", quantity="1", price="100", fx_rate="1"),
    ]
    result = report(rows, [quote("2026-03-03", 110, "USD")], [rate("2026-03-03", "0.85")])
    pnl = result["pnl"]
    holding = result["holdings"][0]
    lot = holding["lots"][0]
    assert pnl["net_pnl_before_fx"] == holding["unrealized_pnl_before_fx"] == lot["net_pnl_before_fx"] == D(10)
    assert pnl["net_pnl_before_fx_pct"] == holding["unrealized_return_before_fx_pct"] == D("0.10")
    assert lot["base_return_before_fx_pct"] == D("0.10")
    assert pnl["net_pnl"] == holding["unrealized"] == lot["net_pnl"] == D("-6.50")
    assert result["summary"]["total_return_pct"] == holding["base_return_pct"] == lot["base_return_pct"] == D("-0.065")


def test_closed_fixed_fx_pnl_uses_actual_sale_fee_and_survives_unknown_open_lot():
    closed = [
        event("deposit", currency="USD", amount="101", fx_rate="1"),
        event("buy", currency="USD", quantity="1", price="100", fee="1", fx_rate="1"),
        event("sell", "2026-03-03", currency="USD", quantity="1", price="110", fee="2", fx_rate="0.85"),
    ]
    result = report(closed, rates=[rate("2026-03-03", "0.85")])
    assert not result["holdings"]
    closed_holding = result["asset_performance"][0]
    assert closed_holding["realized_pnl_before_fx"] == closed_holding["net_pnl_before_fx"] == D("7.30")
    assert closed_holding["realized"] == result["pnl"]["net_pnl"] == D("-9.20")
    assert result["pnl"]["realized_pnl_before_fx"] == result["pnl"]["net_pnl_before_fx"] == D("7.30")

    reopened = [*closed, event("buy", "2026-03-04", currency="USD", quantity="1", price="110", fee="1")]
    result = report(reopened, [quote("2026-03-04", 120, "USD")], day="2026-03-04")
    holding = result["holdings"][0]
    assert holding["realized_pnl_before_fx"] == result["pnl"]["realized_pnl_before_fx"] == D("7.30")
    assert holding["unrealized_pnl_before_fx"] is None
    assert holding["net_pnl_before_fx"] is None
