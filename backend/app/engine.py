"""Portfolio accounting and valuation independent of storage and transport."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from itertools import pairwise

ZERO = Decimal(0)
ONE = Decimal(1)
DAY = timedelta(days=1)


def _decimal(value):
    return ZERO if value is None or value == "" else Decimal(str(value))


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(value)


def _add(*values):
    return None if None in values else sum(values, ZERO)


def _subtract(left, right):
    return None if left is None or right is None else left - right


def _ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator else None


def _symbol(value):
    return (value or "").strip().upper()


def _key(row):
    return _symbol(row.get("ticker") or row.get("isin")), _symbol(row.get("exchange"))


def _currency(row):
    return _symbol(row.get("currency")) or "EUR"


def _confirmed(row):
    return (row.get("status") or "confirmed") == "confirmed"


def _ordered(rows):
    # The repository supplies stable insertion order, including for same-day rows.
    return sorted(rows, key=lambda row: _day(row["date"]))


def validate_ledger(transactions):
    """Reject transaction sequences that would cause negative security balances."""
    with localcontext() as context:
        context.prec = 40
        quantities = defaultdict(lambda: ZERO)
        for row in _ordered(transactions):
            kind = row["type"]
            if not _confirmed(row) or kind not in {"buy", "sell", "split"}:
                continue
            key = _key(row)
            quantity = _decimal(row.get("quantity"))
            if not key[0] or not quantity.is_finite() or quantity <= ZERO:
                raise ValueError("A security and positive quantity are required.")
            if kind == "buy":
                quantities[key] += quantity
            elif kind == "sell":
                if quantity > quantities[key]:
                    raise ValueError(
                        f"{key[0]} sale on {_day(row['date'])} exceeds holdings "
                        f"of {quantities[key]:f}."
                    )
                quantities[key] -= quantity
            else:
                quantities[key] *= quantity


class _Series:
    def __init__(self, rows):
        by_date = {}
        for row in rows:
            day = _day(row["date"])
            previous = by_date.get(day)
            if previous is None or row.get("source") == "manual" or previous.get("source") != "manual":
                by_date[day] = row
        self.days = sorted(by_date)
        self.rows = [by_date[day] for day in self.days]

    def latest(self, day, max_days=None):
        index = bisect_right(self.days, day) - 1
        if index < 0:
            return None
        observed = self.days[index]
        if max_days is not None and (day - observed).days > max_days:
            return None
        return observed, self.rows[index]


class _Market:
    def __init__(self, prices, rates):
        self.prices = self._group(prices, _key)
        self.rates = self._group(rates, _currency)

    @staticmethod
    def _group(rows, key):
        groups = defaultdict(list)
        for row in rows:
            groups[key(row)].append(row)
        return {key: _Series(group) for key, group in groups.items()}

    def quote(self, key, day, historical=False, since=None):
        series = self.prices.get(key)
        if series is None:
            return None
        # The weekend can use Friday's close. A weekday without an observation is a gap.
        max_days = max(0, day.weekday() - 4) if historical else None
        observation = series.latest(day, max_days)
        return observation if observation and (since is None or observation[0] >= since) else None

    def rate(self, currency, day, historical=True):
        if currency == "EUR":
            return ONE, day
        series = self.rates.get(currency)
        observation = series.latest(day, 7 if historical else None) if series else None
        if observation is None:
            return None, None
        observed, row = observation
        return _decimal(row["rate"]), observed

    def factor(self, currency, base, day, historical=True, anchor=None):
        if currency == base:
            return ONE
        origin = anchor if anchor is not None and currency != "EUR" else self.rate(
            currency, day, historical
        )[0]
        target = self.rate(base, day, historical)[0]
        return _ratio(origin, target)

    def convert(self, amount, currency, base, day, historical=True, anchor=None):
        factor = self.factor(currency, base, day, historical, anchor)
        return amount * factor if factor is not None else (ZERO if amount == ZERO else None)

    def execution(self, row, base, amount):
        supplied = row.get("fx_rate")
        anchor = _decimal(supplied) if supplied not in (None, "") else None
        return self.convert(amount, _currency(row), base, _day(row["date"]), anchor=anchor)


@dataclass
class _Lot:
    quantity: Decimal
    local_unit_cost: Decimal
    base_cost: Decimal | None
    currency: str
    factor: Decimal | None


@dataclass
class _Position:
    average: bool
    metadata: dict = field(default_factory=dict)
    lots: list[_Lot] = field(default_factory=list)
    quantity: Decimal = ZERO
    average_basis: Decimal | None = ZERO
    realized: Decimal | None = ZERO
    realized_asset: Decimal | None = ZERO
    realized_fx: Decimal | None = ZERO
    purchases: Decimal | None = ZERO
    dividends: Decimal | None = ZERO
    last_split: date | None = None

    @property
    def basis(self):
        return self.average_basis if self.average else _add(*(lot.base_cost for lot in self.lots))

    def buy(self, lot):
        self.lots.append(lot)
        self.quantity += lot.quantity
        self.average_basis = _add(self.average_basis, lot.base_cost)

    def remember(self, row):
        for name in ("ticker", "name", "isin", "exchange", "asset_type", "sector", "country"):
            if row.get(name):
                self.metadata[name] = row[name]
        if row.get("currency") and (row["type"] == "buy" or "currency" not in self.metadata):
            self.metadata["currency"] = row["currency"]

    def consume(self, quantity):
        total = self.quantity
        self.quantity -= quantity
        if quantity == total:
            consumed, self.lots = self.lots, []
            basis = self.average_basis if self.average else _add(*(lot.base_cost for lot in consumed))
            self.average_basis = ZERO
            return consumed, basis
        sold_basis = None
        if self.average and self.average_basis is not None:
            sold_basis = (self.average_basis / total) * quantity
            self.average_basis -= sold_basis
        remaining = quantity
        consumed = []
        open_lots = []
        for index, lot in enumerate(self.lots):
            take = min(lot.quantity, max(ZERO, remaining))
            if self.average and index < len(self.lots) - 1:
                take = lot.quantity * quantity / total
            fraction = take / lot.quantity
            cost = lot.base_cost * fraction if lot.base_cost is not None else None
            if take > ZERO:
                consumed.append(_Lot(take, lot.local_unit_cost, cost, lot.currency, lot.factor))
            if lot.quantity > take:
                open_lots.append(_Lot(
                    lot.quantity - take, lot.local_unit_cost, _subtract(lot.base_cost, cost),
                    lot.currency, lot.factor,
                ))
            remaining -= take
        self.lots = open_lots
        if not self.average:
            sold_basis = _add(*(lot.base_cost for lot in consumed))
        return consumed, sold_basis


def _holding_effect(market, lots, basis, unit_price, terminal_value, currency, day, historical, anchor=None):
    if terminal_value is None:
        return None, None
    marked_at_entry_fx = ZERO
    for lot in lots:
        local_terminal = market.convert(unit_price, currency, lot.currency, day, historical, anchor)
        if local_terminal is None or lot.factor is None:
            return None, None
        marked_at_entry_fx += local_terminal * lot.quantity * lot.factor
    return _subtract(marked_at_entry_fx, basis), terminal_value - marked_at_entry_fx


class _Portfolio:
    def __init__(self, market, base, average):
        self.market = market
        self.base = base
        self.average = average
        self.positions = {}
        self.cash = defaultdict(lambda: ZERO)
        self.cash_book = ZERO
        self.net_contributions = ZERO
        self.dividends = ZERO
        self.fees = ZERO
        self.standalone_fees = ZERO
        self.monthly_contributions = defaultdict(lambda: ZERO)

    def apply(self, row):
        kind = row["type"]
        currency = _currency(row)
        amount = _decimal(row.get("amount"))
        fee = _decimal(row.get("fee"))
        quantity = _decimal(row.get("quantity"))
        gross_trade = _decimal(row.get("price")) * quantity
        position = None
        if kind in {"buy", "sell", "split", "dividend"} and _key(row)[0]:
            position = self.positions.setdefault(_key(row), _Position(average=self.average))
            position.remember(row)

        if kind == "buy":
            outflow = gross_trade + fee
            cost = self.market.execution(row, self.base, outflow)
            factor = self.market.execution(row, self.base, ONE)
            position.buy(_Lot(quantity, outflow / quantity, cost, currency, factor))
            position.purchases = _add(position.purchases, cost)
            cash_movement = -outflow
        elif kind == "sell":
            cash_movement = gross_trade - fee
            proceeds = self.market.execution(row, self.base, cash_movement)
            used, basis = position.consume(quantity)
            position.realized = _add(position.realized, _subtract(proceeds, basis))
            asset, fx = _holding_effect(
                self.market, used, basis, cash_movement / quantity, proceeds, currency, _day(row["date"]),
                True, _decimal(row["fx_rate"]) if row.get("fx_rate") not in (None, "") else None,
            )
            position.realized_asset = _add(position.realized_asset, asset)
            position.realized_fx = _add(position.realized_fx, fx)
        elif kind == "split":
            position.quantity *= quantity
            for lot in position.lots:
                lot.quantity *= quantity
                lot.local_unit_cost /= quantity
            position.last_split = _day(row["date"])
            return ZERO
        elif kind == "dividend":
            cash_movement = amount - _decimal(row.get("tax")) - fee
            income = self.market.execution(row, self.base, cash_movement)
            self.dividends = _add(self.dividends, income)
            if position:
                position.dividends = _add(position.dividends, income)
        elif kind == "fee":
            cash_movement = -amount
            standalone = self.market.execution(row, self.base, amount)
            self.standalone_fees = _add(self.standalone_fees, standalone)
            self.fees = _add(self.fees, standalone)
        else:
            cash_movement = amount if kind == "deposit" else -amount

        if kind in {"buy", "sell", "dividend"}:
            self.fees = _add(self.fees, self.market.execution(row, self.base, fee))

        self.cash[currency] += cash_movement
        movement = self.market.execution(row, self.base, cash_movement)
        self.cash_book = _add(self.cash_book, movement)
        if kind in {"deposit", "withdrawal"}:
            self.net_contributions = _add(self.net_contributions, movement)
            month = _day(row["date"]).isoformat()[:7]
            self.monthly_contributions[month] = _add(self.monthly_contributions[month], movement)
            return movement
        return ZERO

    def snapshot(self, day, historical=True):
        positions = {}
        missing = []
        for key, position in self.positions.items():
            quantity = position.quantity
            quote = None
            value = ZERO
            if quantity:
                quote = self.market.quote(key, day, historical, position.last_split)
                if quote is None:
                    value = None
                    missing.append(f"{key[0]}{f' on {key[1]}' if key[1] else ''} price")
                else:
                    _, row = quote
                    value = self.market.convert(
                        _decimal(row["price"]) * quantity, _currency(row), self.base, day, historical,
                    )
                    if value is None:
                        missing.append(f"{_currency(row)}/{self.base} exchange rate")
            basis = position.basis
            if basis is None:
                missing.append(f"{key[0]} acquisition exchange rate")
            if position.realized is None:
                missing.append(f"{key[0]} execution exchange rate")
            positions[key] = (quantity, basis, value, quote)

        cash = {}
        for currency, balance in sorted(self.cash.items()):
            if balance == ZERO:
                continue
            value = self.market.convert(balance, currency, self.base, day, historical)
            if value is None:
                missing.append(f"{currency}/{self.base} exchange rate")
            cash[currency] = {
                "currency": currency, "balance": balance, "value": value,
                "fx_date": self.market.rate(currency, day, historical)[1],
            }

        if self.net_contributions is None:
            missing.append("Historical contribution exchange rate")
        if self.dividends is None:
            missing.append("Historical dividend exchange rate")
        cash_value = _add(*(entry["value"] for entry in cash.values()))
        return {
            "positions": positions, "cash_breakdown": list(cash.values()), "cash": cash_value,
            "value": _add(cash_value, *(mark[2] for mark in positions.values())),
            "realized": _add(*(position.realized for position in self.positions.values())),
            "unrealized": _add(*(_subtract(mark[2], mark[1]) for mark in positions.values())),
            "missing": list(dict.fromkeys(missing)),
        }

    def detail(self, day, snapshot):
        rows = []
        for key, position in self.positions.items():
            quantity, basis, value, quote = snapshot["positions"][key]
            price_date, observation = quote if quote else (None, None)
            price = _decimal(observation["price"]) if observation else None
            currency = _currency(observation or position.metadata)
            unrealized = _subtract(value, basis)
            unrealized_asset, unrealized_fx = (ZERO, ZERO)
            if quantity and price is None:
                unrealized_asset, unrealized_fx = (None, None)
            elif quantity:
                unrealized_asset, unrealized_fx = _holding_effect(
                    self.market, position.lots, basis, price, value, currency, day, False,
                )
            average_price = None
            if quantity and all(lot.currency == currency for lot in position.lots):
                average_price = sum(
                    (lot.quantity * lot.local_unit_cost for lot in position.lots), ZERO,
                ) / quantity
            total_return = _add(position.realized, unrealized, position.dividends)
            rows.append({
                **{name: position.metadata.get(name, "") for name in (
                    "ticker", "name", "isin", "exchange", "asset_type", "sector", "country",
                )},
                "holding_key": "@".join(key), "currency": currency,
                "quantity": quantity, "average_price": average_price, "average_cost": _ratio(basis, quantity),
                "cost_basis": basis, "price": price, "price_date": price_date,
                "price_source": observation.get("source") if observation else None,
                "price_stale": price_date is not None and price_date < day,
                "fx_date": self.market.rate(currency, day, False)[1] if price_date else None,
                "value": value, "realized": position.realized, "unrealized": unrealized,
                "dividends": position.dividends, "total_return": total_return,
                "total_return_pct": _ratio(total_return, position.purchases),
                "weight": _ratio(value, snapshot["value"]),
                "asset_effect": _add(position.realized_asset, unrealized_asset),
                "fx_effect": _add(position.realized_fx, unrealized_fx),
            })
        return sorted(rows, key=lambda row: (-(row["value"] or ZERO), row["holding_key"]))


class _TimeWeighted:
    def __init__(self):
        self.multiplier = ONE
        self.previous_value = None
        self.valid = True

    def step(self, value, flow):
        if not self.valid:
            return None
        if flow is None or (value is None and flow != ZERO):
            self.valid = False
            return None
        if value is None:
            return None
        if self.previous_value is None or self.previous_value == ZERO:
            if flow > ZERO and value >= ZERO:
                # A position can be opened with a same-day initial contribution.
                self.multiplier *= value / flow
            elif value != ZERO or flow != ZERO:
                self.valid = False
                return None
        elif self.previous_value < ZERO or value - flow < ZERO:
            self.valid = False
            return None
        else:
            self.multiplier *= (value - flow) / self.previous_value
        self.previous_value = value
        return self.multiplier - ONE


def _exponential_value(terms, point):
    # A common positive factor keeps the discount exponent <= 0 without
    # changing the roots or signs of the function.
    endpoint = terms[-1][0] if point < ZERO else terms[0][0]
    return sum((amount * ((endpoint - elapsed) * point).exp()
                for elapsed, amount in terms), ZERO)


def _bisect_cash_flow_root(terms, low, high, low_value):
    for _ in range(90):
        mid = (low + high) / 2
        value = _exponential_value(terms, mid)
        if value == ZERO:
            return mid
        if (value > ZERO) == (low_value > ZERO):
            low, low_value = mid, value
        else:
            high = mid
    return (low + high) / 2


def _cash_flow_roots(terms, sign_changes):
    lower, upper = Decimal(-16), Decimal(16)
    if not sign_changes:
        return []
    turns = []
    if sign_changes > 1:
        first_sign = terms[0][1] > ZERO
        shift = next(elapsed for elapsed, amount in terms if (amount > ZERO) != first_sign)
        # Multiplying by exp(shift * r) preserves the roots. Its derivative
        # has one fewer sign change, allowing its roots to isolate every
        # monotone interval even when several XIRRs are close together.
        derivative = [(elapsed - shift, (shift - elapsed) * amount)
                      for elapsed, amount in terms if elapsed != shift]
        turns = _cash_flow_roots(derivative, sign_changes - 1)
    points = [lower, *turns, upper]
    magnitudes = [_exponential_value(terms, point) for point in points]
    epsilon = max(abs(amount) for _, amount in terms) * Decimal("1e-27")
    roots = []
    for index, point in enumerate(points):
        value = magnitudes[index]
        # A stationary root may be tangent and would evade a sign-only test.
        if 0 < index < len(points) - 1 and abs(value) <= epsilon:
            magnitudes[index] = ZERO
            value = ZERO
        if value == ZERO:
            roots.append(point)
        if index:
            previous_value = magnitudes[index - 1]
            if value and previous_value and (value > ZERO) != (previous_value > ZERO):
                roots.append(_bisect_cash_flow_root(terms, points[index - 1], point, previous_value))
    return roots


def xirr(cash_flows):
    """Annualized dated cash flow return, or None without a unique stable root."""
    with localcontext() as context:
        context.prec = 40
        grouped = defaultdict(lambda: ZERO)
        for day, amount in cash_flows:
            if amount is None:
                return None
            grouped[_day(day)] += _decimal(amount)
        flows = sorted((day, amount) for day, amount in grouped.items() if amount)
        if len(flows) < 2:
            return None
        sign_changes = sum((left[1] > ZERO) != (right[1] > ZERO) for left, right in pairwise(flows))
        # Highly alternating cash flows are numerically sensitive even when a
        # root exists. Return unavailable instead of reporting an arbitrary rate.
        if not 1 <= sign_changes <= 12:
            return None
        origin = flows[0][0]
        years = [(Decimal((day - origin).days) / 365, amount) for day, amount in flows]
        roots = _cash_flow_roots(years, sign_changes)
        return roots[0].exp() - ONE if len(roots) == 1 else None


def _dividends(rows, market, base, as_of):
    entries = []
    groups = {name: {} for name in ("monthly", "yearly", "by_asset")}
    totals = {"gross": ZERO, "tax": ZERO, "fee": ZERO, "net": ZERO}
    for row in rows:
        if row["type"] != "dividend" or (_confirmed(row) and _day(row["date"]) > as_of):
            continue
        day = _day(row["date"])
        gross, tax, fee = (_decimal(row.get(key)) for key in ("amount", "tax", "fee"))
        original = {"gross": gross, "tax": tax, "fee": fee, "net": gross - tax - fee}
        converted = {key: market.execution(row, base, amount) for key, amount in original.items()}
        ticker = row.get("ticker") or row.get("isin") or ""
        entries.append({
            "id": row.get("id"), "date": day, "name": row.get("name") or ticker, "ticker": ticker,
            "currency": _currency(row), "status": row.get("status") or "confirmed",
            "fx_rate": market.execution(row, "EUR", ONE), **original,
            **{f"{key}_base": amount for key, amount in converted.items()},
        })
        if _confirmed(row):
            labels = {"monthly": day.isoformat()[:7], "yearly": str(day.year), "by_asset": ticker or "Other"}
            for key, amount in converted.items():
                totals[key] = _add(totals[key], amount)
            for dimension, label in labels.items():
                values = groups[dimension].setdefault(label, {"name": label, **dict.fromkeys(totals, ZERO)})
                for key, amount in converted.items():
                    values[key] = _add(values[key], amount)
    return {
        "entries": list(reversed(entries)), **totals,
        **{dimension: [values[label] for label in sorted(values)] for dimension, values in groups.items()},
    }


def _allocation(holdings, cash):
    groups = {dimension: defaultdict(lambda: ZERO) for dimension in ("asset", "sector", "country", "currency")}
    for row in holdings:
        if row["value"] is None:
            continue
        labels = {
            "asset": row["ticker"] or row["name"] or row["holding_key"],
            "sector": row["sector"] or "Unclassified", "country": row["country"] or "Unclassified",
            "currency": row["currency"],
        }
        for dimension, label in labels.items():
            groups[dimension][label] += row["value"]
    for row in cash:
        if row["value"] is not None:
            groups["currency"][row["currency"]] += row["value"]
    result = {}
    for dimension, values in groups.items():
        total = sum((abs(value) for value in values.values()), ZERO)
        entries = [
            {"name": name, "value": value, "weight": _ratio(abs(value), total)}
            for name, value in values.items() if value
        ]
        result[dimension] = sorted(entries, key=lambda row: (-abs(row["value"]), row["name"]))
    return result


def _analyze(transactions, prices, rates, settings, as_of):
    rows = _ordered(transactions)
    base = _symbol(settings.get("base_currency")) or "EUR"
    benchmark_key = _symbol(settings.get("benchmark_ticker")), _symbol(settings.get("benchmark_exchange"))
    market = _Market(prices, rates)
    book = _Portfolio(market, base, settings.get("cost_basis") == "average")
    events = defaultdict(list)
    for row in rows:
        day = _day(row["date"])
        if day <= as_of and _confirmed(row):
            events[day].append(row)

    history = []
    external_flows = []
    twr = _TimeWeighted()
    benchmark_open = benchmark_twr = benchmark_start = None
    high_water = ONE
    day = min(events, default=as_of)
    today_flow = ZERO
    while events and day <= as_of:
        flow = _add(*(book.apply(row) for row in events.get(day, ())))
        if flow is None or flow:
            external_flows.append((day, -flow if flow is not None else None))
        today_flow = flow
        mark = book.snapshot(day)
        value = mark["value"]
        performance = twr.step(value, flow)
        drawdown = None
        if performance is not None:
            wealth_index = ONE + performance
            high_water = max(high_water, wealth_index)
            if high_water:
                drawdown = wealth_index / high_water - ONE

        benchmark = benchmark_portfolio = None
        quote = market.quote(benchmark_key, day, historical=True) if benchmark_key[0] else None
        if quote is not None:
            _, row = quote
            benchmark_value = market.convert(_decimal(row["price"]), _currency(row), base, day)
            if benchmark_open is None and benchmark_value and performance is not None:
                benchmark_open, benchmark_twr, benchmark_start = benchmark_value, performance, day
            if benchmark_open and benchmark_value is not None:
                benchmark = benchmark_value / benchmark_open - ONE
                if performance is not None and ONE + benchmark_twr:
                    benchmark_portfolio = (ONE + performance) / (ONE + benchmark_twr) - ONE

        history.append({
            "date": day, "value": value, "net_contributions": book.net_contributions,
            "realized": mark["realized"], "unrealized": mark["unrealized"],
            "drawdown": drawdown, "performance": performance, "benchmark": benchmark,
            "benchmark_portfolio": benchmark_portfolio,
        })
        if day == as_of:
            break
        day += DAY

    current = book.snapshot(as_of, historical=False)
    details = book.detail(as_of, current)
    holdings = [row for row in details if row["quantity"]]
    total_return = _subtract(current["value"], book.net_contributions)
    prev_value = history[-2]["value"] if len(history) > 1 else None
    # Daily change requires observed closes, even if a stale quote is usable for the overview.
    observed_today = history[-1]["value"] if history else None
    daily = _subtract(_subtract(observed_today, prev_value), today_flow)
    cash_fx = _subtract(current["cash"], book.cash_book)
    return {
        "summary": {
            "value": current["value"], "net_contributions": book.net_contributions,
            "total_return": total_return,
            "total_return_pct": _ratio(total_return, book.net_contributions) if book.net_contributions
            and book.net_contributions > ZERO else None,
            "daily_change": daily, "daily_change_pct": _ratio(daily, prev_value),
            "realized": current["realized"], "unrealized": current["unrealized"],
            "dividends": book.dividends, "cash": current["cash"],
            "asset_effect": _add(*(row["asset_effect"] for row in details)),
            "fx_effect": _add(cash_fx, *(row["fx_effect"] for row in details)),
            "cash_fx_effect": cash_fx, "cash_breakdown": current["cash_breakdown"],
            "twr": history[-1]["performance"] if history else None,
            "xirr": xirr([*external_flows, (as_of, current["value"])]) if history
            and observed_today is not None and observed_today == current["value"] else None,
            "fees": book.fees, "standalone_fees": book.standalone_fees, "as_of": as_of,
            "missing": current["missing"],
        },
        "holdings": holdings, "asset_performance": details, "history": history,
        "allocation": _allocation(holdings, current["cash_breakdown"]),
        "dividends": _dividends(rows, market, base, as_of),
        "contributions": [
            {"month": month, "amount": amount} for month, amount in sorted(book.monthly_contributions.items())
        ],
        "benchmark_start": benchmark_start,
    }


def analyze(transactions, prices, rates, settings, as_of=None):
    """Replay the ledger and return decimal-valued report data."""
    with localcontext() as context:
        context.prec = 40
        return _analyze(transactions, prices, rates, settings, _day(as_of) if as_of else date.today())
