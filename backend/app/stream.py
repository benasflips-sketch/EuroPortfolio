"""Keep a Twelve Data price stream attached to the local portfolio."""

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from time import monotonic
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from . import database
from .database import Book, Close, ExchangeRate, MarketConnection
from .engine import analyze
from .ledger import book_settings
from .market import MarketData, _targets
from .providers import TwelveDataProvider
from .schemas import Price, Rate

Target = tuple[str, str, str | None]
CONFIG_INTERVAL = 5
WRITE_INTERVAL = 2
HEARTBEAT_INTERVAL = 10
RECONNECT_INTERVAL = 30


class StreamRejected(Exception):
    """The provider declined the subscription."""


def _topic(target: Target) -> str:
    ticker, exchange, _ = target
    if not exchange:
        return f"{ticker}/EUR"
    mic = TwelveDataProvider.venue(exchange)
    venue = next((name for name, code in TwelveDataProvider.exchange_mics.items() if code == mic), mic)
    return f"{ticker}:{venue}"


def _observation(event: dict, target: Target) -> Price | Rate | None:
    ticker, exchange, currency = target
    symbol = event.get("symbol")
    if symbol not in (_topic(target), ticker if exchange else f"{ticker}/EUR"):
        return None
    timestamp = event.get("timestamp")
    if type(timestamp) is not int or timestamp <= 0 or timestamp > datetime.now().timestamp() + 300:
        return None
    try:
        day = datetime.fromtimestamp(timestamp).date()
        if not exchange:
            return Rate(date=day, currency=ticker, rate=event["price"], source="twelvedata", observed_at=timestamp)
        reported_venue = event.get("mic_code") or event.get("exchange")
        if not isinstance(reported_venue, str) or (
            TwelveDataProvider.venue(reported_venue.upper()) != TwelveDataProvider.venue(exchange)
        ):
            return None
        quote = Price(ticker=ticker, exchange=exchange, date=day, currency=event["currency"],
                      price=event["price"], source="twelvedata", observed_at=timestamp)
        if quote.price <= 0 or (currency and quote.currency != currency
                               and not {currency, quote.currency} <= {"GBP", "GBX"}):
            return None
        return quote
    except (KeyError, ValueError, OverflowError, OSError):
        return None


class MarketStream:
    def __init__(self, market: MarketData):
        self.db = market.db
        self.snapshot = None
        self.targets: tuple[Target, ...] = ()
        self.status = ("", "off", None, None)
        self.version = 0

    def public_status(self, connection: MarketConnection | None, enabled: bool) -> dict:
        revision, state, last_tick, issue = self.status
        if not connection or not enabled:
            state, last_tick, issue = "off", None, None
        elif connection.revision != revision or state == "off":
            state, last_tick, issue = "connecting", None, None
        return {"state": state, "last_tick": last_tick, "issue": issue, "version": self.version}

    def _configuration(self) -> tuple[str, str, tuple[Target, ...]] | None:
        with self.db.session() as session:
            settings = book_settings(session.get(Book, "real"))
            connection = session.get(MarketConnection, "real")
            if not connection or not settings.get("stream_market_data"):
                return None
            revision, key = connection.revision, connection.api_key
            transactions = [row.payload for row in database.ledger(session, "real")]
            snapshot = (settings, transactions, datetime.now().date())
            if self.snapshot != snapshot:
                prices = database.prices(session, "real")
                rates = database.rates(session, "real")
        if self.snapshot != snapshot:
            report = analyze(transactions, prices, rates, settings)
            targets, _ = _targets(report, settings, prices)
            self.targets = tuple(targets)
            self.snapshot = snapshot
        return revision, key, self.targets

    def _store(self, revision: str, observations: dict) -> int:
        prices = [row.model_dump(mode="json") for row in observations.values() if isinstance(row, Price)]
        rates = [row.model_dump(mode="json") for row in observations.values() if isinstance(row, Rate)]
        with self.db.session(write=True) as session:
            connection = session.get(MarketConnection, "real")
            settings = book_settings(session.get(Book, "real"))
            if not connection or connection.revision != revision or not settings.get("stream_market_data"):
                return 0
            return (
                database.upsert_market_records(session, "real", Close, prices, provider_updates=True)
                + database.upsert_market_records(session, "real", ExchangeRate, rates, provider_updates=True)
            )

    async def run(self) -> None:
        while True:
            config = await asyncio.to_thread(self._configuration)
            if config is None:
                self.status = ("", "off", None, None)
            else:
                revision, key, targets = config
                if not targets:
                    self.status = (revision, "waiting", None, None)
                else:
                    try:
                        await self._receive(revision, key, targets)
                        continue
                    except (OSError, TimeoutError, WebSocketException, StreamRejected) as error:
                        reason = str(error) if isinstance(error, StreamRejected) else "Live stream disconnected."
                        self.status = (revision, "fallback", self.status[2], reason)
                    for _ in range(RECONNECT_INTERVAL // CONFIG_INTERVAL):
                        await asyncio.sleep(CONFIG_INTERVAL)
                        if await asyncio.to_thread(self._configuration) != config:
                            break
                    continue
            await asyncio.sleep(CONFIG_INTERVAL)

    async def _receive(self, revision: str, key: str, targets: tuple[Target, ...]) -> None:
        self.status = (revision, "connecting", self.status[2] if self.status[0] == revision else None, None)
        pending: dict[tuple, Price | Rate] = {}
        targets_by_symbol: dict[str, list[Target]] = {}
        for target in targets:
            topic = _topic(target)
            targets_by_symbol.setdefault(topic, []).append(target)
            if target[1]:
                targets_by_symbol.setdefault(target[0], []).append(target)
        endpoint = "wss://ws.twelvedata.com/v1/quotes/price?" + urlencode({"apikey": key})
        async with connect(endpoint, open_timeout=8, close_timeout=1, max_size=262_144) as socket:
            await socket.send(json.dumps({
                "action": "subscribe", "params": {"symbols": ",".join(sorted({_topic(target) for target in targets}))},
            }))
            self.status = (revision, "waiting", self.status[2], None)
            next_check = monotonic() + CONFIG_INTERVAL
            next_write = monotonic() + WRITE_INTERVAL
            next_heartbeat = monotonic() + HEARTBEAT_INTERVAL
            while True:
                now = monotonic()
                if now >= next_check:
                    if await asyncio.to_thread(self._configuration) != (revision, key, targets):
                        return
                    next_check = now + CONFIG_INTERVAL
                if now >= next_write:
                    if pending:
                        rows = await asyncio.to_thread(self._store, revision, pending)
                        if rows:
                            self.version += 1
                        pending.clear()
                    next_write = now + WRITE_INTERVAL
                if now >= next_heartbeat:
                    await socket.send('{"action":"heartbeat"}')
                    next_heartbeat = now + HEARTBEAT_INTERVAL
                try:
                    raw = await asyncio.wait_for(socket.recv(), timeout=1)
                except TimeoutError:
                    continue
                try:
                    event = json.loads(raw, parse_float=Decimal)
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("event") == "subscribe-status":
                    refused = event.get("fails") or event.get("status") == "error"
                    if refused and not event.get("success"):
                        raise StreamRejected("Twelve Data declined these symbols. Check your plan’s streaming coverage.")
                    issue = "Some symbols are unavailable on the live stream." if refused else None
                    self.status = (revision, "waiting", self.status[2], issue)
                elif event.get("status") == "error":
                    raise StreamRejected("Twelve Data declined the stream. Check your key and plan’s streaming access.")
                elif event.get("event") == "price":
                    symbol = event.get("symbol")
                    if not isinstance(symbol, str):
                        continue
                    for target in targets_by_symbol.get(symbol, ()):
                        row = _observation(event, target)
                        if row is None:
                            continue
                        record = row.model_dump(mode="json")
                        index = database.price_key(record) if isinstance(row, Price) else database.rate_key(record)
                        previous = pending.get(index)
                        if previous is None or row.observed_at >= previous.observed_at:
                            pending[index] = row
                            last_tick = max(self.status[2] or 0, row.observed_at)
                            self.status = (revision, "live", last_tick, self.status[3])
