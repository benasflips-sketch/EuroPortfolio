"""Deterministic fictional prices and activity for the isolated demo book."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from .benchmarks import BENCHMARKS
from .schemas import Price, Rate, Transaction


@dataclass(frozen=True)
class Instrument:
    ticker: str
    exchange: str
    name: str
    asset_type: str
    sector: str
    country: str
    currency: str
    starting_price: str
    shares: str
    drift: int


INSTRUMENTS = (
    Instrument("VWCE", "XETR", "Vanguard FTSE All-World", "ETF", "Diversified",
               "Global", "EUR", "109.75", "255", 5),
    Instrument("NVDA", "XNAS", "NVIDIA Corporation", "Stock", "Technology",
               "United States", "USD", "122.30", "120", 16),
    Instrument("MSFT", "XNAS", "Microsoft Corporation", "Stock", "Technology",
               "United States", "USD", "401.10", "47", 8),
    Instrument("ASML", "XAMS", "ASML Holding", "Stock", "Technology",
               "Netherlands", "EUR", "640.25", "25", 10),
    Instrument("AAPL", "XNAS", "Apple Inc.", "Stock", "Technology",
               "United States", "USD", "167.25", "70", 3),
    Instrument("AGGH", "XETR", "iShares Core Global Aggregate Bond", "Bond ETF", "Fixed Income",
               "Global", "EUR", "4.82", "1785", 1),
)
INDEX_START = {"EUNL": "88.40", "SXR8": "512.60"}
BENCHMARK = Instrument("IWDA", "XAMS", "iShares Core MSCI World", "ETF", "Diversified",
                       "Global", "EUR", "91.80", "0", 5)


def demo_records(today: date) -> tuple[list[dict], list[dict], list[dict]]:
    start = today - timedelta(days=325)
    while start.weekday() > 4:
        start += timedelta(days=1)
    rng = Random(26035)
    instruments = (*INSTRUMENTS, BENCHMARK)
    levels = {asset.ticker: Decimal(asset.starting_price) for asset in instruments}
    quotes: list[dict] = []
    fx_rates: list[dict] = []
    closes: dict[tuple[date, str], Decimal] = {}
    usd_rates: dict[date, Decimal] = {}
    usd_rate = Decimal("0.910000")
    market_day = 0

    for offset in range((today - start).days + 1):
        day = start + timedelta(days=offset)
        if day.weekday() < 5:
            shared = rng.randint(-80, 84)
            for asset in instruments:
                variation = rng.randint(-54, 54)
                if asset.asset_type == "Bond ETF":
                    shared_move = shared // 6
                    variation //= 6
                else:
                    shared_move = shared
                drift = asset.drift
                if 58 <= market_day <= 71:
                    drift -= 38
                if 131 <= market_day <= 143:
                    drift -= 26
                if 144 <= market_day <= 155:
                    drift += 45
                if market_day:
                    levels[asset.ticker] *= Decimal(10_000 + shared_move + variation + drift) / 10_000
                close = levels[asset.ticker].quantize(Decimal("0.01"))
                quotes.append(Price(
                    ticker=asset.ticker, exchange=asset.exchange, date=day, currency=asset.currency,
                    price=close, source="demo",
                ).model_dump(mode="json"))
            if market_day:
                usd_rate *= Decimal(10_000 + rng.randint(-17, 15)) / 10_000
            fx_rates.append(Rate(
                date=day, currency="USD", rate=usd_rate.quantize(Decimal("0.000001")), source="demo",
            ).model_dump(mode="json"))
            market_day += 1
        for asset in instruments:
            closes[(day, asset.ticker)] = levels[asset.ticker].quantize(Decimal("0.01"))
        usd_rates[day] = usd_rate.quantize(Decimal("0.000001"))

    # Index trackers for the benchmark chart, on their own random stream so the demo book is unchanged.
    index_rng = Random(7741)
    for index in BENCHMARKS:
        level = Decimal(INDEX_START[index.ticker])
        for offset in range((today - start).days + 1):
            day = start + timedelta(days=offset)
            if day.weekday() > 4:
                continue
            if offset:
                level *= Decimal(10_000 + index_rng.randint(-95, 99) + 4) / 10_000
            quotes.append(Price(ticker=index.ticker, exchange=index.exchange, date=day, currency=index.currency,
                                price=level.quantize(Decimal("0.01")), source="demo").model_dump(mode="json"))

    transactions: list[dict] = []

    def add(day: date, tx_type: str, *, asset: Instrument | None = None, **values):
        metadata = {}
        if asset:
            metadata = {
                "ticker": asset.ticker, "exchange": asset.exchange, "name": asset.name,
                "sector": asset.sector, "asset_type": asset.asset_type, "country": asset.country,
                "currency": asset.currency,
            }
        currency = values.get("currency", metadata.get("currency", "EUR"))
        tx = Transaction(
            id=f"demo-{len(transactions) + 1:03d}", date=day, type=tx_type,
            broker="Demo brokerage", fx_rate=usd_rates.get(day) if currency == "USD" else Decimal(1),
            **(metadata | values),
        )
        transactions.append(tx.model_dump(mode="json"))

    add(start, "deposit", amount="56900", name="EUR cash funding")
    add(start, "deposit", currency="USD", amount="49500", name="USD cash funding")
    for asset in INSTRUMENTS:
        add(start, "buy", asset=asset, quantity=asset.shares, price=asset.starting_price,
            fee="1.25")

    for offset, amount in ((38, "1250"), (80, "850"), (110, "2200"), (145, "700"),
                           (174, "1350"), (203, "1560"), (235, "1125"), (267, "940"), (297, "1850")):
        add(start + timedelta(days=offset), "deposit", amount=amount, name="Monthly contribution")

    for offset, asset, units in ((83, INSTRUMENTS[0], "12"), (190, INSTRUMENTS[5], "175"),
                                 (316, INSTRUMENTS[0], "8")):
        day = start + timedelta(days=offset)
        add(day, "buy", asset=asset, quantity=units, price=closes[(day, asset.ticker)], fee="1.25")
    sale_day = start + timedelta(days=227)
    add(sale_day, "sell", asset=INSTRUMENTS[1], quantity="12",
        price=closes[(sale_day, INSTRUMENTS[1].ticker)], fee="1.25")

    for offset, asset, gross, tax in (
        (53, INSTRUMENTS[2], "40.42", "6.06"),
        (108, INSTRUMENTS[4], "18.20", "2.73"),
        (145, INSTRUMENTS[3], "132.50", "19.88"),
        (187, INSTRUMENTS[2], "42.30", "6.35"),
        (240, INSTRUMENTS[4], "19.60", "2.94"),
        (277, INSTRUMENTS[3], "138.75", "20.81"),
        (322, INSTRUMENTS[2], "43.71", "6.56"),
    ):
        day = start + timedelta(days=offset)
        if day <= today:
            add(day, "dividend", asset=asset, amount=gross, tax=tax)
    add(today + timedelta(days=21), "dividend", asset=INSTRUMENTS[4], amount="21.00",
        tax="3.15", status="estimated")
    transactions.sort(key=lambda tx: tx["date"])
    return transactions, quotes, fx_rates
