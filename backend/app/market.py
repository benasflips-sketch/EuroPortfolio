"""Refresh the observations used by the local portfolio engine."""

from datetime import UTC, datetime
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4

from . import database
from .database import Book, Close, Database, ExchangeRate, MarketConnection
from .engine import analyze
from .ledger import book_settings
from .providers import QuoteUnavailable, TwelveDataProvider
from .schedule import Planner
from .schemas import CURRENCIES, Price

# The basic provider tier allows eight credits per minute; the planner paces the daily allowance.
CREDITS_PER_REFRESH = 8
MIN_REFRESH_INTERVAL = 65


class MarketDisconnected(RuntimeError):
    pass


class MarketRefreshBusy(RuntimeError):
    pass


def _targets(report: dict, settings: dict, prices: list[dict]):
    assets = {}
    currencies = {entry["currency"] for entry in report["summary"]["cash_breakdown"]}
    issues = []
    for holding in report["holdings"]:
        currencies.add(holding["currency"])
        ticker, exchange = holding["ticker"], holding["exchange"]
        if not TwelveDataProvider.valid_ticker(ticker) or not TwelveDataProvider.mic(exchange):
            issues.append(f"{ticker or holding['isin']}: Add a ticker and MIC exchange code to fetch its price.")
        else:
            assets[(ticker, exchange)] = holding["currency"]

    benchmark = (settings["benchmark_ticker"], settings["benchmark_exchange"])
    if benchmark[0] and benchmark not in assets:
        if TwelveDataProvider.valid_ticker(benchmark[0]) and TwelveDataProvider.mic(benchmark[1]):
            assets[benchmark] = None
            latest = next((row for row in reversed(prices)
                           if (row["ticker"], row["exchange"]) == benchmark
                           and row["date"] <= report["summary"]["as_of"].isoformat()), None)
            if latest:
                currencies.add(latest["currency"])
        else:
            issues.append(f"{benchmark[0]} benchmark: Add a MIC exchange code to fetch its price.")
    if currencies or assets:
        currencies.add(settings["base_currency"])
    if "GBX" in currencies:
        currencies.add("GBP")
    fx = [(currency, "", None) for currency in CURRENCIES if currency != "EUR" and currency in currencies]
    symbols = [(ticker, exchange, currency) for (ticker, exchange), currency in sorted(assets.items())]
    return fx + symbols, issues


class MarketData:
    def __init__(self, db: Database, provider: TwelveDataProvider):
        self.db = db
        self.provider = provider
        self.lock = Lock()
        self.last_attempt = ("", float("-inf"))
        self.planner = Planner()
        self.planner_revision = ""
        self.result = ("", {})

    def status(self, connection: MarketConnection | None = None) -> dict:
        revision, result = self.result
        return {
            "connected": connection is not None, "checked_at": None, "prices": 0, "rates": 0,
            "remaining": 0, "issues": [], "interval_s": None, "credits_used": 0,
            "daily_credits": self.planner.daily_credits,
        } | (result if connection and revision == connection.revision else {})

    def configure(self, key: str | None) -> dict:
        connection = MarketConnection(workspace="real", revision=uuid4().hex, api_key=key) if key else None
        with self.db.session(write=True) as session:
            previous = session.get(MarketConnection, "real")
            if connection:
                if previous and previous.api_key == key:
                    return self.status(previous)
                session.merge(connection)
            elif previous:
                session.delete(previous)
            return self.status(connection)

    def refresh(self) -> dict:
        if not self.lock.acquire(blocking=False):
            raise MarketRefreshBusy("Market data is already refreshing.")
        try:
            return self._refresh()
        finally:
            self.lock.release()

    def _refresh(self) -> dict:
        with self.db.session() as session:
            connection = session.get(MarketConnection, "real")
            if connection is None:
                raise MarketDisconnected("Enter a Twelve Data API key in Settings.")
            attempted_revision, attempted_at = self.last_attempt
            cooldown = MIN_REFRESH_INTERVAL - (monotonic() - attempted_at)
            if connection.revision == attempted_revision and cooldown > 0:
                return self.status(connection) | {"cached": True, "retry_after_s": ceil(cooldown)}
            revision, key = connection.revision, connection.api_key
            settings = book_settings(session.get(Book, "real"))
            transactions = [row.payload for row in database.ledger(session, "real")]
            prices, rates = database.prices(session, "real"), database.rates(session, "real")
        report = analyze(transactions, prices, rates, settings)
        targets, issues = _targets(report, settings, prices)
        if revision != self.planner_revision:
            self.planner.reset()
            self.planner_revision = revision
        now = datetime.now(UTC)
        due = self.planner.due(targets, now)
        batch = due[:min(CREDITS_PER_REFRESH, self.planner.credits_left(now))]
        if due and not batch:
            issues.append("Today’s Twelve Data credits are used up. Updates resume after midnight UTC.")
        price_updates, rate_updates = [], []
        attempted = 0
        if batch:
            self.last_attempt = revision, monotonic()
        for target in batch:
            symbol, exchange, currency = target
            attempted += 1
            try:
                if exchange:
                    quote: Price = self.provider.quote(key, symbol, exchange, currency)
                    price_updates.append(quote.model_dump(mode="json"))
                    self.planner.record(target, now, quote.date)
                else:
                    rate_updates.append(self.provider.rate(key, symbol).model_dump(mode="json"))
                    self.planner.record(target, now)
            except QuoteUnavailable as error:
                label = f"{symbol} · {exchange}" if exchange else f"{symbol}/EUR"
                issues.append(f"{label}: {error}")
                if error.stop:
                    break
                # Retry a listing the provider could not price on its normal schedule, not every minute.
                self.planner.record(target, now)
        self.planner.spend(attempted, now)
        interval = self.planner.stock_interval(targets, now)
        if not batch:
            # Nothing is due: keep the last check's counts and refresh only the schedule details.
            previous = self.result[1] if self.result[0] == revision else {}
            result = previous | {
                "remaining": len(due), "issues": issues, "interval_s": interval,
                "credits_used": self.planner.used, "daily_credits": self.planner.daily_credits,
            }
            self.result = revision, result
            return {"connected": True, **self.status(), **result, "cached": False, "attempted": 0}

        with self.db.session(write=True) as session:
            active = session.get(MarketConnection, "real")
            if active is None or active.revision != revision:
                raise MarketDisconnected("The market-data connection changed during the refresh.")
            price_count = database.upsert_market_records(
                session, "real", Close, price_updates, provider_updates=True,
            )
            rate_count = database.upsert_market_records(
                session, "real", ExchangeRate, rate_updates, provider_updates=True,
            )
            if price_count < len(price_updates):
                issues.append("Manual prices or newer live quotes were kept for matching dates.")
            result = {
                "checked_at": datetime.now(UTC).isoformat(), "prices": price_count, "rates": rate_count,
                "remaining": len(due) - attempted, "issues": issues,
                "interval_s": interval,
                "credits_used": self.planner.used, "daily_credits": self.planner.daily_credits,
            }
        self.result = revision, result
        return {"connected": True, **result, "cached": False, "attempted": attempted}
