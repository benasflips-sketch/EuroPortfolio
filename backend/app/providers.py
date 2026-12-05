"""Optional market data providers. Asset closes are supplied locally."""

import csv
from datetime import date
from decimal import Decimal, DecimalException
from io import StringIO
from typing import Protocol
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .schemas import CURRENCIES, Rate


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
