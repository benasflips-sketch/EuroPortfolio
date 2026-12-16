"""Optional exchange-rate and quote providers."""

import csv
import json
import re
from datetime import date, datetime
from decimal import Decimal, DecimalException
from io import StringIO
from typing import ClassVar, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from .schemas import CURRENCIES, Price, Rate, _currency_code


class ProviderUnavailable(RuntimeError):
    """The provider was unreachable or its response could not be used."""


class ExchangeRateProvider(Protocol):
    def fetch(self, start: date, end: date) -> list[Rate]: ...


class ECBProvider:
    endpoint = "https://data-api.ecb.europa.eu/service/data/EXR"
    max_response = 16_000_000

    def fetch(self, start: date, end: date) -> list[Rate]:
        currency_key = "+".join(currency for currency in CURRENCIES if currency != "EUR")
        params = urlencode({"startPeriod": start.isoformat(), "endPeriod": end.isoformat(),
                            "format": "csvdata"})
        url = f"{self.endpoint}/D.{currency_key}.EUR.SP00.A?{params}"
        request = Request(url, headers={"Accept": "text/csv", "User-Agent": "EuroPortfolio/0.1"})
        try:
            with urlopen(request, timeout=15) as response:
                payload = response.read(self.max_response + 1)
            if len(payload) > self.max_response:
                raise ProviderUnavailable("The ECB returned a response that was too large.")
            rows = csv.DictReader(StringIO(payload.decode("utf-8-sig"), newline=""))
            columns = {"CURRENCY", "TIME_PERIOD", "OBS_VALUE"}
            if not columns.issubset(rows.fieldnames or ()):
                raise ProviderUnavailable("The ECB returned an unexpected data format.")
            rates = []
            for row in rows:
                if not row["OBS_VALUE"]:
                    continue
                currency = row["CURRENCY"]
                if currency not in CURRENCIES or currency == "EUR":
                    continue
                day = date.fromisoformat(row["TIME_PERIOD"])
                if start <= day <= end:
                    value = Decimal(row["OBS_VALUE"])
                    if value.is_finite() and value > 0:
                        rate = (Decimal(1) / value).quantize(Decimal("0.000000000000000001"))
                        rates.append(Rate(date=day, currency=currency, rate=rate, source="ecb"))
            return rates
        except (URLError, OSError, UnicodeError, csv.Error, DecimalException, ValueError):
            raise ProviderUnavailable(
                "ECB rates are unavailable. Cached and manual exchange rates are still usable."
            ) from None


class QuoteUnavailable(ProviderUnavailable):
    def __init__(self, message: str, *, stop: bool = False):
        super().__init__(message)
        self.stop = stop


class PlanUnavailable(QuoteUnavailable):
    """The provider answered, but the user's plan does not include this data."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TwelveDataProvider:
    endpoint = "https://api.twelvedata.com"
    max_response = 64_000
    opener = build_opener(_NoRedirect())
    exchange_mics: ClassVar[dict[str, str]] = {
        "NASDAQ": "XNAS", "NYSE": "XNYS", "NYSE ARCA": "ARCX", "NYSEARCA": "ARCX", "AMEX": "XASE",
        "XETRA": "XETR", "LSE": "XLON", "TSX": "XTSE", "SIX": "XSWX",
    }

    # Twelve Data files Nasdaq listings under their market tier (Global Select, Global Market,
    # Capital Market), while brokers and users usually write the operating MIC XNAS.
    nasdaq_mics: ClassVar[frozenset[str]] = frozenset({"XNAS", "XNGS", "XNMS", "XNCM"})
    search_limit = 20

    @classmethod
    def mic(cls, exchange: str) -> str | None:
        if exchange in cls.exchange_mics:
            return cls.exchange_mics[exchange]
        return exchange if re.fullmatch(r"[A-Z0-9]{4}", exchange) else None

    @classmethod
    def venue(cls, exchange: str) -> str | None:
        """The MIC that identifies a trading venue, treating Nasdaq market tiers as one venue."""
        mic = cls.mic(exchange)
        return "XNAS" if mic in cls.nasdaq_mics else mic

    @classmethod
    def venue_params(cls, exchange: str) -> dict[str, str]:
        venue = cls.venue(exchange)
        if venue == "XNAS":
            return {"exchange": "NASDAQ"}
        return {"mic_code": venue} if venue else {}

    @staticmethod
    def valid_ticker(ticker: str) -> bool:
        return re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,31}", ticker) is not None

    @staticmethod
    def _error(code) -> QuoteUnavailable:
        if code in (401, "401"):
            return QuoteUnavailable("Twelve Data rejected the API key. Check it in Settings.", stop=True)
        if code in (429, "429"):
            return QuoteUnavailable("Twelve Data's request limit was reached.", stop=True)
        if code in (403, "403"):
            return QuoteUnavailable("This quote may require different exchange coverage or a different plan.")
        if code in (400, 404, "400", "404"):
            return QuoteUnavailable("Twelve Data could not find a quote for this symbol and exchange.")
        return QuoteUnavailable("Twelve Data did not return a usable response for this request.")

    def _request(self, path: str, key: str, max_bytes: int | None = None, **params: str) -> dict:
        limit = max_bytes or self.max_response
        query = urlencode({**params, "apikey": key, "format": "JSON"})
        request = Request(f"{self.endpoint}/{path}?{query}", headers={
            "Accept": "application/json", "User-Agent": "EuroPortfolio/0.1",
        })
        try:
            with self.opener.open(request, timeout=8) as response:
                body = response.read(limit + 1)
            if len(body) > limit:
                raise QuoteUnavailable("Twelve Data returned too much data for this request.")
            data = json.loads(body, parse_float=Decimal)
        except HTTPError as error:
            raise self._error(error.code) from None
        except (URLError, OSError):
            raise QuoteUnavailable("Twelve Data could not be reached. Stored quotes are still available.", stop=True) from None
        except (UnicodeError, ValueError):
            raise QuoteUnavailable("Twelve Data returned an unreadable response for this request.") from None
        if not isinstance(data, dict):
            raise QuoteUnavailable("Twelve Data returned an unexpected response for this request.")
        if data.get("status") == "error":
            raise self._error(data.get("code"))
        return data

    def quote(self, key: str, ticker: str, exchange: str, expected_currency: str | None) -> Price:
        venue = self.venue(exchange)
        if not venue or not self.valid_ticker(ticker):
            raise QuoteUnavailable("Use a ticker and an exchange code such as XNAS or XETR.")
        data = self._request("quote", key, symbol=ticker, interval="1day", eod="false", **self.venue_params(exchange))
        try:
            if (data["symbol"] != ticker or not isinstance(data["mic_code"], str)
                    or self.venue(data["mic_code"]) != venue):
                raise QuoteUnavailable("The provider returned a different listing.")
            if not isinstance(data["datetime"], str):
                raise TypeError
            observed = date.fromisoformat(data["datetime"][:10])
            price = Price(ticker=ticker, exchange=exchange, date=observed, currency=data["currency"],
                          price=data["close"], source="twelvedata")
            if observed > date.today() or price.price <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise QuoteUnavailable("The provider returned an invalid price, currency, or date.") from None
        currencies = {"GBP", "GBX"}
        if (
            expected_currency and price.currency != expected_currency
            and not {expected_currency, price.currency}.issubset(currencies)
        ):
            raise QuoteUnavailable("The quote currency differs from the holding's currency. Check the listing.")
        return price

    def rate(self, key: str, currency: str) -> Rate:
        symbol = f"{currency}/EUR"
        data = self._request("exchange_rate", key, symbol=symbol, dp="10")
        try:
            if data["symbol"] != symbol:
                raise QuoteUnavailable("The provider returned a different currency pair.")
            timestamp = data["timestamp"]
            if not isinstance(timestamp, int) or timestamp <= 0 or timestamp > datetime.now().timestamp() + 300:
                raise ValueError
            observed = datetime.fromtimestamp(timestamp).date()
            return Rate(date=observed, currency=currency, rate=data["rate"], source="twelvedata", observed_at=timestamp)
        except (KeyError, ValueError, OverflowError, OSError):
            raise QuoteUnavailable("The provider returned an invalid exchange rate or date.") from None

    def search(self, key: str, query: str) -> list[dict]:
        """Listings matching a name, ticker or ISIN that EuroPortfolio can price and value."""
        data = self._request("symbol_search", key, symbol=query, outputsize=str(self.search_limit))
        rows = data.get("data")
        if not isinstance(rows, list):
            raise QuoteUnavailable("Twelve Data returned an unexpected search response.")
        supported = {*CURRENCIES, "GBX"}
        matches, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            ticker, mic, currency = row.get("symbol"), row.get("mic_code"), row.get("currency")
            if not all(isinstance(value, str) for value in (ticker, mic, currency)):
                continue
            ticker, mic, currency = ticker.strip().upper(), mic.strip().upper(), _currency_code(currency)
            if not self.valid_ticker(ticker) or not re.fullmatch(r"[A-Z0-9]{4}", mic) or currency not in supported:
                continue
            if (ticker, mic) in seen:
                continue
            seen.add((ticker, mic))
            text = {field: value.strip()[:limit] if isinstance(value := row.get(field), str) else ""
                    for field, limit in (("instrument_name", 200), ("exchange", 64),
                                         ("instrument_type", 100), ("country", 100))}
            matches.append({
                "ticker": ticker, "exchange": mic, "currency": currency, "name": text["instrument_name"],
                "venue": text["exchange"], "asset_type": text["instrument_type"], "country": text["country"],
            })
        return matches

    def history(self, key: str, ticker: str, exchange: str, start: date) -> list[Price]:
        """Daily closes from start to today in one request (one credit)."""
        venue = self.venue(exchange)
        if not venue or not self.valid_ticker(ticker):
            raise QuoteUnavailable("Use a ticker and an exchange code such as XNAS or XETR.")
        data = self._request(
            "time_series", key, max_bytes=2_000_000, symbol=ticker, interval="1day",
            start_date=start.isoformat(), outputsize="5000", **self.venue_params(exchange),
        )
        meta, values = data.get("meta"), data.get("values")
        if not isinstance(meta, dict) or not isinstance(values, list):
            raise QuoteUnavailable("Twelve Data returned an unexpected price history.")
        currency = meta.get("currency")
        if meta.get("symbol") != ticker or not isinstance(currency, str):
            raise QuoteUnavailable("The provider returned a different listing.")
        closes = []
        for row in values:
            try:
                observed = date.fromisoformat(str(row["datetime"])[:10])
                price = Price(ticker=ticker, exchange=exchange, date=observed, currency=_currency_code(currency),
                              price=row["close"], source="twelvedata")
            except (KeyError, TypeError, ValueError):
                continue
            if start <= observed <= date.today() and price.price > 0:
                closes.append(price)
        return closes

    def dividends(self, key: str, ticker: str, exchange: str, start: date, end: date) -> list[dict]:
        """Ex-dates and per-share amounts, including announced future ones.

        The dividends endpoint is only part of paid Twelve Data plans; on the free plan the
        provider answers 403, which raises PlanUnavailable.
        """
        if not self.venue(exchange) or not self.valid_ticker(ticker):
            raise QuoteUnavailable("Use a ticker and an exchange code such as XNAS or XETR.")
        try:
            data = self._request(
                "dividends", key, symbol=ticker, start_date=start.isoformat(), end_date=end.isoformat(),
                **self.venue_params(exchange),
            )
        except QuoteUnavailable as error:
            if "different plan" in str(error):
                raise PlanUnavailable("Dividend dates need a paid Twelve Data plan.") from None
            raise
        rows = data.get("dividends")
        if not isinstance(rows, list):
            raise QuoteUnavailable("Twelve Data returned an unexpected dividend response.")
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        currency = meta.get("currency") if isinstance(meta.get("currency"), str) else None
        result = []
        for row in rows:
            try:
                ex_date = date.fromisoformat(str(row["ex_date"])[:10])
                amount = Decimal(str(row["amount"]))
            except (KeyError, TypeError, ValueError, ArithmeticError):
                continue
            if amount > 0:
                result.append({"ex_date": ex_date, "amount": amount,
                               "currency": _currency_code(currency) if currency else None})
        return sorted(result, key=lambda row: row["ex_date"])
