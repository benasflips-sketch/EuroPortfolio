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
from .schemas import CURRENCIES

# The basic provider tier allows eight credits per minute. Rotate through larger books.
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
        self.cursor = 0
        self.last_targets = ()
        self.result = ("", {})

    def status(self, connection: MarketConnection | None = None) -> dict:
        revision, result = self.result
        return {
            "connected": connection is not None, "checked_at": None, "prices": 0, "rates": 0,
            "remaining": 0, "issues": [],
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
        signature = revision, tuple(targets)
        if signature != self.last_targets:
            self.cursor = 0
            self.last_targets = signature
        batch = (targets[self.cursor:] + targets[:self.cursor])[:CREDITS_PER_REFRESH]
        price_updates, rate_updates = [], []
        attempted = 0
        if batch:
            self.last_attempt = revision, monotonic()
        for symbol, exchange, currency in batch:
            attempted += 1
            try:
                if exchange:
                    price_updates.append(self.provider.quote(key, symbol, exchange, currency).model_dump(mode="json"))
                else:
                    rate_updates.append(self.provider.rate(key, symbol).model_dump(mode="json"))
            except QuoteUnavailable as error:
                label = f"{symbol} · {exchange}" if exchange else f"{symbol}/EUR"
                issues.append(f"{label}: {error}")
                if error.stop:
                    break
        if targets:
            self.cursor = (self.cursor + attempted) % len(targets)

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
                "remaining": len(targets) - attempted, "issues": issues,
            }
        self.result = revision, result
        return {"connected": True, **result, "cached": False}
