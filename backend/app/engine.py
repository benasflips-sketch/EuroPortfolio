"""Portfolio accounting and valuation independent of storage and transport."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal, getcontext, localcontext
from itertools import pairwise

from .benchmarks import BENCHMARKS

ZERO = Decimal(0)
ONE = Decimal(1)
DAY = timedelta(days=1)
PENCE = Decimal(100)
SOURCE_PRIORITY = {"ecb": 0, "twelvedata": 1, "demo": 2, "manual": 3}


def _decimal(value):
    return ZERO if value is None or value == "" else Decimal(str(value))


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(value)


def _add(*values):
    if None in values:
        return None
    nonzero = [value for value in values if value]
    if not nonzero:
        return ZERO
    if len(nonzero) == 1:
        return nonzero[0]
    # The marks are finite Decimals. Preserve the digits of their differences
    # so attribution and cash waterfalls reconcile even when signs cancel.
    scale = min(value.as_tuple().exponent for value in nonzero)
    magnitude = max(value.adjusted() for value in nonzero)
    precision = magnitude - scale + len(str(len(nonzero))) + 1
    if precision <= getcontext().prec:
        return sum(nonzero, ZERO)
    with localcontext() as context:
        context.prec = precision
        return sum(nonzero, ZERO)


def _subtract(left, right):
    return _add(left, None if right is None else right.copy_negate())


def _scale(value, factor):
    if value == ZERO or factor == ZERO:
        return ZERO
    if value is None or factor is None:
        return None
    precision = len(value.as_tuple().digits) + len(factor.as_tuple().digits)
    if precision <= getcontext().prec:
        return value * factor
    with localcontext() as context:
        context.prec = precision
        return value * factor


def _ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator else None


def _symbol(value):
    return (value or "").strip().upper()


def _key(row):
    return _symbol(row.get("ticker") or row.get("isin")), _symbol(row.get("exchange"))


def _currency(row):
    return _symbol(row.get("currency")) or "EUR"


def _economic_currency(currency):
    return "GBP" if currency == "GBX" else currency


def _unit_factor(origin, target):
    if origin == target:
        return ONE
    return (ONE / PENCE if origin == "GBX" else PENCE) if _economic_currency(origin) == _economic_currency(target) else None


def _confirmed(row):
    return (row.get("status") or "confirmed") == "confirmed"


def _ordered(rows):
    # The repository supplies stable insertion order, including for same-day rows.
    return sorted(rows, key=lambda row: _day(row["date"]))


def unfunded_purchases(transactions):
    """IDs of buys that would take a cash balance below zero, oldest first.

    These are purchases recorded without the deposit that paid for them. Marking them as
    paid with new money leaves every cash balance at or above zero.
    """
    with localcontext() as context:
        context.prec = 68
        balances = defaultdict(lambda: ZERO)
        unfunded = []
        for row in _ordered(transactions):
            kind = row["type"]
            if not _confirmed(row) or kind == "split" or (kind in {"buy", "sell"} and row.get("external_cash") is True):
                continue
            currency = _currency(row)
            cash_currency = _economic_currency(currency)
            amount, fee = _decimal(row.get("amount")), _decimal(row.get("fee"))
            gross = _scale(_decimal(row.get("price")), _decimal(row.get("quantity")))
            movement = {
                "buy": -(gross + fee), "sell": gross - fee, "deposit": amount, "withdrawal": -amount,
                "fee": -amount, "dividend": amount - _decimal(row.get("tax")) - fee,
            }[kind]
            movement = _scale(movement, _unit_factor(currency, cash_currency))
            if kind == "buy" and balances[cash_currency] + movement < ZERO:
                unfunded.append(row["id"])
                continue
            balances[cash_currency] += movement
        return unfunded


def validate_ledger(transactions):
    """Reject transaction sequences that would cause negative security balances."""
    with localcontext() as context:
        context.prec = 68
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
                quantities[key] = _add(quantities[key], quantity)
            elif kind == "sell":
                if quantity > quantities[key]:
                    raise ValueError(
                        f"{key[0]} sale on {_day(row['date'])} exceeds holdings "
                        f"of {quantities[key]:f}."
                    )
                quantities[key] = _subtract(quantities[key], quantity)
            else:
                quantities[key] = _scale(quantities[key], quantity)


class _Series:
    def __init__(self, rows):
        by_date = {}
        for row in rows:
            day = _day(row["date"])
            previous = by_date.get(day)
            priority = SOURCE_PRIORITY.get(row.get("source"), 0)
            if previous is None or priority >= SOURCE_PRIORITY.get(previous.get("source"), 0):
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


@dataclass(frozen=True)
class _Fx:
    factor: Decimal | None
    date: date | None
    source: str | None

    @property
    def rate(self):
        return _ratio(ONE, self.factor)

    def convert(self, amount):
        return _scale(amount, self.factor)


_MISSING_FX = _Fx(None, None, None)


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

    def _eur_fx(self, currency, day):
        if currency == "EUR":
            return _Fx(ONE, day, "identity")
        series = self.rates.get(_economic_currency(currency))
        observation = series.latest(day, 7) if series else None
        if observation is None:
            return _MISSING_FX
        observed, row = observation
        return _Fx(
            _decimal(row["rate"]) * _unit_factor(currency, _economic_currency(currency)),
            observed, row.get("source"),
        )

    def fx(self, currency, base, day, anchor=None):
        direct = _unit_factor(currency, base)
        if direct is not None:
            return _Fx(direct, day, "identity" if currency == base else "unit_conversion")
        origin = anchor if anchor is not None else self._eur_fx(currency, day)
        target = self._eur_fx(base, day)
        factor = _ratio(origin.factor, target.factor)
        if factor is None:
            return _MISSING_FX
        legs = [leg for leg in (origin, target) if leg.source != "identity"]
        if any(leg.date is None for leg in legs):
            # A legacy execution anchor can have a known rate but unknown provenance.
            return _Fx(factor, None, "stored")
        effective_day = min(leg.date for leg in legs)
        sources = list(dict.fromkeys(leg.source for leg in legs if leg.date == effective_day and leg.source))
        return _Fx(factor, effective_day, " / ".join(sources) or None)

    def execution_anchor(self, row):
        day = _day(row["date"])
        currency = _currency(row)
        supplied = row.get("fx_rate")
        if currency == "EUR" or supplied in (None, ""):
            return self._eur_fx(currency, day)
        observed = _day(row["fx_date"]) if row.get("fx_date") else None
        return _Fx(_decimal(supplied), observed, row.get("fx_source") or "stored")

    def execution_fx(self, row, base):
        return self.fx(_currency(row), base, _day(row["date"]), self.execution_anchor(row))

    def execution(self, row, base, amount):
        return self.execution_fx(row, base).convert(amount)


@dataclass
class _Lot:
    id: str | None
    date: date
    quantity: Decimal
    purchase_price: Decimal
    currency: str
    fx: _Fx
    gross_local: Decimal
    local_fee: Decimal
    gross_cost: Decimal | None
    fees: Decimal | None

    def split(self, take):
        if take == self.quantity:
            return self, None
        fields = ("gross_local", "local_fee", "gross_cost", "fees")
        consumed = {key: _ratio(_scale(getattr(self, key), take), self.quantity) for key in fields}
        remaining = {key: _subtract(getattr(self, key), consumed[key]) for key in fields}
        return (
            replace(self, quantity=take, **consumed),
            replace(self, quantity=_subtract(self.quantity, take), **remaining),
        )

    def mark(self, price, denomination_fx, quote_fx, current_fx, day):
        local = denomination_fx.convert(price)
        current_value = quote_fx.convert(_scale(price, self.quantity))
        at_entry_fx = self.fx.convert(_scale(local, self.quantity))
        asset = _subtract(at_entry_fx, self.gross_cost)
        currency = _subtract(current_value, at_entry_fx)
        gross = _subtract(current_value, self.gross_cost)
        net = _subtract(gross, self.fees)
        net_before_fx = _subtract(asset, self.fees)
        basis = _add(self.gross_cost, self.fees)
        return {
            "id": self.id, "date": self.date, "quantity": self.quantity, "currency": self.currency,
            "purchase_price": self.purchase_price, "gross_cost": self.gross_cost,
            "acquisition_fx_rate": self.fx.rate, "acquisition_fx_date": self.fx.date,
            "acquisition_fx_source": self.fx.source, "current_price": local,
            "current_fx_rate": current_fx.rate, "current_fx_date": current_fx.date,
            "current_fx_source": current_fx.source, "current_fx_stale": _stale(current_fx, day),
            "value": current_value,
            "local_return_pct": _ratio(_subtract(_scale(local, self.quantity), self.gross_local), self.gross_local),
            "asset_pnl": asset, "currency_pnl": currency, "gross_pnl": gross, "fees": self.fees,
            "net_pnl": net, "gross_return_pct": _ratio(gross, self.gross_cost),
            "base_return_pct": _ratio(net, basis),
            "net_pnl_before_fx": net_before_fx, "base_return_before_fx_pct": _ratio(net_before_fx, basis),
        }


def _stale(fx, day):
    return fx.date is not None and fx.date < day


@dataclass
class _Position:
    average: bool
    metadata: dict = field(default_factory=dict)
    lots: list[_Lot] = field(default_factory=list)
    quantity: Decimal = ZERO
    average_gross: Decimal | None = ZERO
    average_fees: Decimal | None = ZERO
    realized: Decimal | None = ZERO
    realized_before_fx: Decimal | None = ZERO
    realized_asset: Decimal | None = ZERO
    realized_fx: Decimal | None = ZERO
    realized_asset_pnl: Decimal | None = ZERO
    realized_currency_pnl: Decimal | None = ZERO
    realized_gross: Decimal | None = ZERO
    trading_fees: Decimal | None = ZERO
    purchases: Decimal | None = ZERO
    dividends: Decimal | None = ZERO
    last_split: date | None = None

    @property
    def gross_cost(self):
        return self.average_gross if self.average else _add(*(lot.gross_cost for lot in self.lots))

    @property
    def open_fees(self):
        return self.average_fees if self.average else _add(*(lot.fees for lot in self.lots))

    def buy(self, lot):
        self.lots.append(lot)
        self.quantity = _add(self.quantity, lot.quantity)
        if self.average:
            self.average_gross = _add(self.average_gross, lot.gross_cost)
            self.average_fees = _add(self.average_fees, lot.fees)
        self.purchases = _add(self.purchases, lot.gross_cost, lot.fees)
        self.trading_fees = _add(self.trading_fees, lot.fees)

    def remember(self, row):
        for name in ("ticker", "name", "isin", "exchange", "asset_type", "sector", "country"):
            if row.get(name):
                self.metadata[name] = row[name]
        if row.get("currency") and (row["type"] == "buy" or "currency" not in self.metadata):
            self.metadata["currency"] = row["currency"]

    def consume(self, quantity):
        total = self.quantity
        self.quantity = _subtract(total, quantity)
        if quantity == total:
            gross, fees = self.gross_cost, self.open_fees
            consumed, self.lots = self.lots, []
            self.average_gross = self.average_fees = ZERO
            return consumed, gross, fees

        remaining = quantity
        consumed = []
        open_lots = []
        for index, lot in enumerate(self.lots):
            take = min(lot.quantity, max(ZERO, remaining))
            if self.average and index < len(self.lots) - 1:
                take = min(lot.quantity, remaining, _ratio(_scale(lot.quantity, quantity), total))
            if take == ZERO:
                open_lots.append(lot)
                continue
            sold, retained = lot.split(take)
            consumed.append(sold)
            if retained is not None:
                open_lots.append(retained)
            remaining = _subtract(remaining, take)
        self.lots = open_lots

        if not self.average:
            return consumed, _add(*(lot.gross_cost for lot in consumed)), _add(*(lot.fees for lot in consumed))
        sold_gross = _ratio(_scale(self.average_gross, quantity), total)
        sold_fees = _ratio(_scale(self.average_fees, quantity), total)
        self.average_gross = _subtract(self.average_gross, sold_gross)
        self.average_fees = _subtract(self.average_fees, sold_fees)
        # Keep each Decimal pool exactly partitioned when a proportional
        # quantity has a nonterminating decimal expansion.
        for lots, gross, fees in ((consumed, sold_gross, sold_fees), (open_lots, self.average_gross, self.average_fees)):
            if lots and gross is not None:
                lots[-1].gross_cost = _subtract(gross, _add(*(lot.gross_cost for lot in lots[:-1])))
            if lots and fees is not None:
                lots[-1].fees = _subtract(fees, _add(*(lot.fees for lot in lots[:-1])))
        return consumed, sold_gross, sold_fees


@dataclass(frozen=True)
class _Mark:
    quote: tuple | None
    gross_cost: Decimal | None
    fees: Decimal | None
    value: Decimal | None
    current_fx: _Fx
    asset: Decimal | None
    currency: Decimal | None

    @property
    def basis(self):
        return _add(self.gross_cost, self.fees)

    @property
    def gross(self):
        return _subtract(self.value, self.gross_cost)

    @property
    def net(self):
        return _subtract(self.gross, self.fees)

    @property
    def net_before_fx(self):
        return _subtract(self.asset, self.fees)


def _at_entry_fx(market, lots, unit_price, currency, day, anchor=None):
    marks = []
    for lot in lots:
        local_terminal = market.fx(currency, lot.currency, day, anchor).convert(unit_price)
        marks.append(lot.fx.convert(_scale(local_terminal, lot.quantity)))
    return _add(*marks)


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
        self.dividends_before_fees = ZERO
        self.fees = ZERO
        self.standalone_fees = ZERO
        self.monthly_contributions = defaultdict(lambda: ZERO)

    def apply(self, row):
        kind = row["type"]
        currency = _currency(row)
        day = _day(row["date"])
        amount = _decimal(row.get("amount"))
        fee = _decimal(row.get("fee"))
        quantity = _decimal(row.get("quantity"))
        price = _decimal(row.get("price"))
        position = None
        if kind in {"buy", "sell", "split", "dividend"} and _key(row)[0]:
            position = self.positions.setdefault(_key(row), _Position(average=self.average))
            position.remember(row)

        if kind == "split":
            position.quantity = _scale(position.quantity, quantity)
            for lot in position.lots:
                lot.quantity = _scale(lot.quantity, quantity)
                lot.purchase_price /= quantity
            position.last_split = day
            return ZERO

        anchor = self.market.execution_anchor(row)
        fx = self.market.fx(currency, self.base, day, anchor)
        fee_base = fx.convert(fee)
        gross_trade = _scale(price, quantity)

        if kind == "buy":
            position.buy(_Lot(
                row.get("id"), day, quantity, price, currency, fx, gross_trade, fee,
                fx.convert(gross_trade), fee_base,
            ))
            cash_movement = _add(gross_trade, fee).copy_negate()
            movement = _add(fx.convert(gross_trade), fee_base)
            movement = None if movement is None else movement.copy_negate()
        elif kind == "sell":
            cash_movement = _subtract(gross_trade, fee)
            gross_proceeds = fx.convert(gross_trade)
            movement = _subtract(gross_proceeds, fee_base)
            self._sell(position, quantity, gross_proceeds, fee_base, price, fee, currency, day, anchor)
        elif kind == "dividend":
            after_tax = _subtract(amount, _decimal(row.get("tax")))
            cash_movement = _subtract(after_tax, fee)
            converted = fx.convert(after_tax)
            movement = _subtract(converted, fee_base)
            self.dividends_before_fees = _add(self.dividends_before_fees, converted)
            self.dividends = _add(self.dividends, movement)
            if position:
                position.dividends = _add(position.dividends, movement)
        else:
            cash_movement = amount if kind == "deposit" else -amount
            movement = fx.convert(cash_movement)
            if kind == "fee":
                standalone = fx.convert(amount)
                self.standalone_fees = _add(self.standalone_fees, standalone)
                self.fees = _add(self.fees, standalone)

        if kind in {"buy", "sell", "dividend"}:
            self.fees = _add(self.fees, fee_base)

        # New money for a buy, or proceeds withdrawn from a sell, is an implicit deposit or
        # withdrawal of the same amount on the same day: the cash balance does not move.
        external = kind in {"buy", "sell"} and row.get("external_cash") is True
        if not external:
            cash_currency = _economic_currency(currency)
            self.cash[cash_currency] = _add(
                self.cash[cash_currency], _scale(cash_movement, _unit_factor(currency, cash_currency)),
            )
            self.cash_book = _add(self.cash_book, movement)
        if external or kind in {"deposit", "withdrawal"}:
            contribution = (None if movement is None else -movement) if external else movement
            self.net_contributions = _add(self.net_contributions, contribution)
            month = day.isoformat()[:7]
            self.monthly_contributions[month] = _add(self.monthly_contributions[month], contribution)
            return contribution
        return ZERO

    def _sell(self, position, quantity, proceeds, fee_base, price, local_fee, currency, day, anchor):
        used, gross_cost, buy_fees = position.consume(quantity)
        at_entry_fx = _at_entry_fx(self.market, used, price, currency, day, anchor)
        asset = _subtract(at_entry_fx, gross_cost)
        fx = _subtract(proceeds, at_entry_fx)
        gross = _subtract(proceeds, gross_cost)
        position.realized_asset_pnl = _add(position.realized_asset_pnl, asset)
        position.realized_currency_pnl = _add(position.realized_currency_pnl, fx)
        position.realized_gross = _add(position.realized_gross, gross)
        position.trading_fees = _add(position.trading_fees, fee_base)
        realized_fees = _add(buy_fees, fee_base)
        position.realized = _add(position.realized, _subtract(gross, realized_fees))
        position.realized_before_fx = _add(position.realized_before_fx, _subtract(asset, realized_fees))

        # Existing consumers still receive the fee-inclusive decomposition.
        fee_at_entry = _ratio(_at_entry_fx(self.market, used, local_fee, currency, day, anchor), quantity)
        position.realized_asset = _add(position.realized_asset, _subtract(asset, _add(buy_fees, fee_at_entry)))
        position.realized_fx = _add(position.realized_fx, _subtract(fx, _subtract(fee_base, fee_at_entry)))

    def snapshot(self, day, historical=True):
        positions = {}
        missing = []
        for key, position in self.positions.items():
            observation = None
            value = surface_asset = surface_fx = ZERO
            current_fx = _MISSING_FX
            if position.quantity:
                observation = self.market.quote(key, day, historical, position.last_split)
                if observation is None:
                    value = surface_asset = surface_fx = None
                    missing.append(f"{key[0]}{f' on {key[1]}' if key[1] else ''} price")
                else:
                    _, row = observation
                    price, currency = _decimal(row["price"]), _currency(row)
                    current_fx = self.market.fx(currency, self.base, day)
                    value = current_fx.convert(_scale(price, position.quantity))
                    if current_fx.factor is None:
                        missing.append(f"{currency}/{self.base} exchange rate")
                    at_entry_fx = _at_entry_fx(self.market, position.lots, price, currency, day)
                    surface_asset = _subtract(at_entry_fx, position.gross_cost)
                    surface_fx = _subtract(value, at_entry_fx)
            gross_cost = position.gross_cost
            fees = position.open_fees
            if gross_cost is None:
                missing.append(f"{key[0]} acquisition exchange rate")
            if position.realized is None:
                missing.append(f"{key[0]} execution exchange rate")
            if observation is not None and surface_asset is None and gross_cost is not None:
                missing.append(f"{key[0]} attribution exchange rate")
            positions[key] = _Mark(observation, gross_cost, fees, value, current_fx, surface_asset, surface_fx)

        cash = []
        for currency, balance in sorted(self.cash.items()):
            if balance == ZERO:
                continue
            fx = self.market.fx(currency, self.base, day)
            value = fx.convert(balance)
            if value is None:
                missing.append(f"{currency}/{self.base} exchange rate")
            cash.append({
                "currency": currency, "balance": balance, "value": value,
                "fx_date": fx.date, "fx_source": fx.source, "fx_stale": _stale(fx, day),
            })

        if self.net_contributions is None:
            missing.append("Historical contribution exchange rate")
        if self.dividends is None:
            missing.append("Historical dividend exchange rate")
        cash_value = _add(*(entry["value"] for entry in cash))
        cash_fx = _subtract(cash_value, self.cash_book)
        asset_pnl = _add(*(_add(self.positions[key].realized_asset_pnl, mark.asset) for key, mark in positions.items()))
        currency_pnl = _add(
            cash_fx, *(_add(self.positions[key].realized_currency_pnl, mark.currency) for key, mark in positions.items()),
        )
        return {
            "positions": positions, "cash_breakdown": cash, "cash": cash_value, "cash_fx": cash_fx,
            "value": _add(cash_value, *(mark.value for mark in positions.values())),
            "realized": _add(*(position.realized for position in self.positions.values())),
            "unrealized": _add(*(mark.net for mark in positions.values())),
            "asset_pnl": asset_pnl, "currency_pnl": currency_pnl,
            "missing": list(dict.fromkeys(missing)),
        }

    def detail(self, day, snapshot):
        rows = []
        for key, position in self.positions.items():
            mark = snapshot["positions"][key]
            price_date, observation = mark.quote if mark.quote else (None, None)
            price = _decimal(observation["price"]) if observation else None
            currency = _currency(observation or position.metadata)
            current_fx = mark.current_fx if observation else self.market.fx(currency, self.base, day)
            shared_currency = all(_economic_currency(lot.currency) == _economic_currency(currency) for lot in position.lots)
            local_gross = local_fees = None
            if position.quantity and shared_currency:
                local_gross = _add(*(_scale(lot.gross_local, _unit_factor(lot.currency, currency)) for lot in position.lots))
                local_fees = _add(*(_scale(lot.local_fee, _unit_factor(lot.currency, currency)) for lot in position.lots))
            total_return = _add(position.realized, mark.net, position.dividends)
            # The move since the previous stored close, at today's exchange rate.
            previous_price = day_change_pct = day_change = None
            series = self.market.prices.get(key)
            if price and price_date and series:
                prior = series.latest(price_date - DAY)
                previous_price = _decimal(prior[1]["price"]) if prior and _currency(prior[1]) == currency else None
                if previous_price:
                    day_change_pct = price / previous_price - ONE
                    day_change = _scale(mark.value, (price - previous_price) / price) if mark.value is not None else None
            gross_pnl = _add(position.realized_gross, mark.gross)
            lots = []
            for lot in position.lots:
                denomination_fx = self.market.fx(currency, lot.currency, day)
                lot_fx = self.market.fx(lot.currency, self.base, day)
                lots.append(lot.mark(price, denomination_fx, current_fx, lot_fx, day))
            rows.append({
                **{name: position.metadata.get(name, "") for name in (
                    "ticker", "name", "isin", "exchange", "asset_type", "sector", "country",
                )},
                "holding_key": "@".join(key), "currency": currency, "quantity": position.quantity,
                "average_price": _ratio(_add(local_gross, local_fees), position.quantity),
                "average_cost": _ratio(mark.basis, position.quantity),
                "cost_basis": mark.basis, "price": price, "price_date": price_date,
                "price_source": observation.get("source") if observation else None,
                "price_stale": price_date is not None and price_date < day,
                "previous_price": previous_price, "day_change": day_change, "day_change_pct": day_change_pct,
                "fx_date": current_fx.date if observation else None,
                "value": mark.value, "realized": position.realized, "unrealized": mark.net,
                "dividends": position.dividends, "total_return": total_return,
                "total_return_pct": _ratio(total_return, position.purchases),
                "weight": _ratio(mark.value, snapshot["value"]),
                "asset_effect": _add(position.realized_asset, mark.net_before_fx),
                "fx_effect": _add(position.realized_fx, mark.currency),
                "gross_cost": mark.gross_cost, "acquisition_fx_rate": _ratio(local_gross, mark.gross_cost),
                "current_fx_rate": current_fx.rate, "current_fx_date": current_fx.date,
                "current_fx_source": current_fx.source, "current_fx_stale": _stale(current_fx, day),
                "local_return_pct": _ratio(_subtract(_scale(price, position.quantity), local_gross), local_gross),
                "asset_pnl": _add(position.realized_asset_pnl, mark.asset),
                "currency_pnl": _add(position.realized_currency_pnl, mark.currency),
                "gross_pnl": gross_pnl, "fees": position.trading_fees,
                "net_pnl": _subtract(gross_pnl, position.trading_fees),
                "gross_return_pct": _ratio(mark.gross, mark.gross_cost),
                "base_return_pct": _ratio(mark.net, mark.basis),
                "net_pnl_before_fx": _add(position.realized_before_fx, mark.net_before_fx),
                "realized_pnl_before_fx": position.realized_before_fx,
                "unrealized_pnl_before_fx": mark.net_before_fx,
                "unrealized_return_before_fx_pct": _ratio(mark.net_before_fx, mark.basis),
                "realized_asset_pnl": position.realized_asset_pnl,
                "realized_currency_pnl": position.realized_currency_pnl,
                "unrealized_asset_pnl": mark.asset, "unrealized_currency_pnl": mark.currency,
                "lots": lots,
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
            "currency": _economic_currency(row["currency"]),
        }
        for dimension, label in labels.items():
            groups[dimension][label] = _add(groups[dimension][label], row["value"])
    for row in cash:
        if row["value"] is not None:
            groups["currency"][row["currency"]] = _add(groups["currency"][row["currency"]], row["value"])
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
            benchmark_value = market.fx(_currency(row), base, day).convert(_decimal(row["price"]))
            if benchmark_open is None and benchmark_value and performance is not None:
                benchmark_open, benchmark_twr, benchmark_start = benchmark_value, performance, day
            if benchmark_open and benchmark_value is not None:
                benchmark = benchmark_value / benchmark_open - ONE
                if performance is not None and ONE + benchmark_twr:
                    benchmark_portfolio = (ONE + performance) / (ONE + benchmark_twr) - ONE

        index_values = {}
        for index in BENCHMARKS:
            observed = market.quote((index.ticker, index.exchange), day, historical=True)
            index_values[index.id] = market.fx(_currency(observed[1]), base, day).convert(
                _decimal(observed[1]["price"])) if observed else None
        history.append({
            "benchmarks": index_values,
            "date": day, "value": value, "net_contributions": book.net_contributions,
            "realized": mark["realized"], "unrealized": mark["unrealized"],
            "asset_pnl": mark["asset_pnl"], "currency_pnl": mark["currency_pnl"],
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
    total_return_before_fx = _subtract(_add(current["asset_pnl"], book.dividends_before_fees), book.fees)
    contribution_basis = book.net_contributions if book.net_contributions and book.net_contributions > ZERO else None
    prev_value = history[-2]["value"] if len(history) > 1 else None
    # Daily change requires observed closes, even if a stale quote is usable for the overview.
    observed_today = history[-1]["value"] if history else None
    daily = _subtract(_subtract(observed_today, prev_value), today_flow)
    cash_fx = current["cash_fx"]
    return {
        "summary": {
            "value": current["value"], "net_contributions": book.net_contributions,
            "total_return": total_return,
            "total_return_pct": _ratio(total_return, contribution_basis),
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
        "pnl": {
            "asset_pnl": current["asset_pnl"], "currency_pnl": current["currency_pnl"],
            "cash_fx_pnl": cash_fx, "realized_pnl": current["realized"], "unrealized_pnl": current["unrealized"],
            "gross_pnl": _add(current["asset_pnl"], current["currency_pnl"]), "fees": book.fees,
            "dividends": book.dividends_before_fees, "net_pnl": total_return,
            "net_pnl_before_fx": total_return_before_fx,
            "net_pnl_before_fx_pct": _ratio(total_return_before_fx, contribution_basis),
            "realized_pnl_before_fx": _add(*(row["realized_pnl_before_fx"] for row in details)),
            "unrealized_pnl_before_fx": _add(*(row["unrealized_pnl_before_fx"] for row in details)),
        },
        "holdings": holdings, "asset_performance": details, "history": history,
        "allocation": _allocation(holdings, current["cash_breakdown"]),
        "dividends": _dividends(rows, market, base, as_of),
        "contributions": [
            {"month": month, "amount": amount} for month, amount in sorted(book.monthly_contributions.items())
        ],
        "benchmark_start": benchmark_start,
        "benchmarks": [
            {"id": index.id, "name": index.name, "ticker": index.ticker, "exchange": index.exchange}
            for index in BENCHMARKS
        ],
    }


def analyze(transactions, prices, rates, settings, as_of=None):
    """Replay the ledger and return decimal-valued report data."""
    with localcontext() as context:
        context.prec = 68
        return _analyze(transactions, prices, rates, settings, _day(as_of) if as_of else date.today())
