"""Refresh the observations used by the local portfolio engine."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4

from sqlalchemy import select

from . import database
from .benchmarks import BENCHMARKS
from .database import (
    Book,
    Close,
    Database,
    DividendCache,
    ExchangeRate,
    MarketConnection,
)
from .engine import analyze
from .ledger import book_settings
from .providers import PlanUnavailable, QuoteUnavailable, TwelveDataProvider
from .schedule import Planner
from .schemas import CURRENCIES, Price

# The basic provider tier allows eight credits per minute; the planner paces the daily allowance.
CREDITS_PER_REFRESH = 8
MIN_REFRESH_INTERVAL = 65
# A dividend lookup is a fundamentals request, which Twelve Data prices at 20 credits.
DIVIDEND_CREDITS = 20
DIVIDEND_LOOKUPS_PER_REFRESH = 2
DIVIDEND_MAX_AGE = timedelta(days=7)
DIVIDEND_RETRY_AGE = timedelta(days=1)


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

    if report["holdings"]:
        for index in BENCHMARKS:
            assets.setdefault((index.ticker, index.exchange), index.currency)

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
        self.backfilled: set[tuple[str, str, str]] = set()
        self.dividend_lock = Lock()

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
        history_updates, backfill_issue = self._backfill(key, revision, report, prices, now)
        if backfill_issue:
            issues.append(backfill_issue)
        due = self.planner.due(targets, now)
        budget = CREDITS_PER_REFRESH - (1 if history_updates is not None else 0)
        batch = due[:max(0, min(budget, self.planner.credits_left(now)))]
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
        if history_updates:
            with self.db.session(write=True) as session:
                database.upsert_market_records(session, "real", Close, history_updates, provider_updates=True)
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

    def _backfill(self, key: str, revision: str, report: dict, prices: list[dict], now: datetime):
        """Fetch the full daily history of one benchmark that lacks it. None when nothing was tried."""
        if not report["history"] or not report["holdings"] or self.planner.credits_left(now) < 1:
            return None, None
        start = report["history"][0]["date"]
        for index in BENCHMARKS:
            marker = revision, index.ticker, index.exchange
            if marker in self.backfilled:
                continue
            dates = [row["date"] for row in prices if (row["ticker"], row["exchange"]) == (index.ticker, index.exchange)]
            if dates and min(dates) <= (start + timedelta(days=6)).isoformat():
                self.backfilled.add(marker)
                continue
            self.backfilled.add(marker)
            self.planner.spend(1, now)
            try:
                closes = self.provider.history(key, index.ticker, index.exchange, start - timedelta(days=7))
            except QuoteUnavailable as error:
                return [], f"{index.name} history: {error}"
            return [close.model_dump(mode="json") for close in closes], None
        return None, None

    def dividend_cache(self, workspace: str) -> tuple[dict, str]:
        """Stored dividend rows per listing, and whether the provider plan supplies them."""
        with self.db.session() as session:
            rows = list(session.scalars(select(DividendCache).where(DividendCache.workspace == workspace)))
            connected = session.get(MarketConnection, workspace) is not None
        if not connected:
            return {}, "disconnected"
        if any(row.status == "plan" for row in rows):
            return {}, "unavailable"
        cache = {
            (row.ticker, row.exchange): [
                {"ex_date": date.fromisoformat(item["ex_date"]), "amount": Decimal(item["amount"]),
                 "currency": item.get("currency")} for item in row.payload
            ] for row in rows if row.status == "ok"
        }
        return cache, "available" if rows else "pending"

    def refresh_dividends(self, holdings: list[dict]) -> dict:
        """Look up dividend dates for listings whose stored data is missing or a week old."""
        if not self.dividend_lock.acquire(blocking=False):
            raise MarketRefreshBusy("Dividend dates are already refreshing.")
        try:
            with self.db.session() as session:
                connection = session.get(MarketConnection, "real")
                if connection is None:
                    raise MarketDisconnected("Enter a Twelve Data API key in Settings.")
                key = connection.api_key
                stored = {(row.ticker, row.exchange): row for row in session.scalars(
                    select(DividendCache).where(DividendCache.workspace == "real"))}
            today = date.today()
            now = datetime.now(UTC)
            listings = sorted({(row["ticker"], row["exchange"]) for row in holdings
                               if TwelveDataProvider.valid_ticker(row["ticker"]) and TwelveDataProvider.mic(row["exchange"])})
            stale = []
            for listing in listings:
                row = stored.get(listing)
                age = today - date.fromisoformat(row.fetched_on) if row else None
                limit = DIVIDEND_MAX_AGE if row and row.status == "ok" else DIVIDEND_RETRY_AGE
                if age is None or age >= limit:
                    stale.append(listing)
            looked_up, issues = 0, []
            for ticker, exchange in stale[:DIVIDEND_LOOKUPS_PER_REFRESH]:
                if self.planner.credits_left(now) < DIVIDEND_CREDITS:
                    issues.append("Not enough Twelve Data credits left today to look up dividend dates.")
                    break
                self.planner.spend(DIVIDEND_CREDITS, now)
                looked_up += 1
                try:
                    rows = self.provider.dividends(key, ticker, exchange, today - timedelta(days=400), today + timedelta(days=365))
                    status, payload = "ok", [
                        {"ex_date": row["ex_date"].isoformat(), "amount": str(row["amount"]), "currency": row["currency"]}
                        for row in rows
                    ]
                except PlanUnavailable:
                    status, payload = "plan", []
                except QuoteUnavailable as error:
                    status, payload = "error", []
                    issues.append(f"{ticker} dividends: {error}")
                with self.db.session(write=True) as session:
                    session.merge(DividendCache(workspace="real", ticker=ticker, exchange=exchange,
                                                fetched_on=today.isoformat(), status=status, payload=payload))
                if status == "plan":
                    break
            return {"looked_up": looked_up, "remaining": max(0, len(stale) - looked_up), "issues": issues}
        finally:
            self.dividend_lock.release()
