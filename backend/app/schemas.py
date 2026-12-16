"""Validation at the HTTP and import boundaries."""

import re
from datetime import date as CalendarDate
from decimal import Decimal, localcontext
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)


def _currency_code(value):
    if not isinstance(value, str):
        return value
    code = value.strip()
    # Some broker files use GBp for pence. Preserve that distinction before uppercasing.
    return "GBX" if code == "GBp" else code.upper()


IsoCurrency = Literal["EUR", "USD", "GBP", "CHF", "JPY", "SEK", "NOK", "CAD", "AUD"]
Currency = Annotated[IsoCurrency, BeforeValidator(_currency_code)]
QuoteCurrency = Annotated[Literal[IsoCurrency, "GBX"], BeforeValidator(_currency_code)]
CURRENCIES = ("EUR", "USD", "GBP", "CHF", "JPY", "SEK", "NOK", "CAD", "AUD")
Workspace = Literal["real", "demo"]
TransactionType = Literal["buy", "sell", "dividend", "deposit", "withdrawal", "fee", "split"]
ExecutionFxSource = Literal["execution", "manual", "ecb", "twelvedata", "demo", "identity"]
HISTORICAL_FX_MAX_AGE_DAYS = 7
PositiveDecimal = Annotated[Decimal, Field(gt=0, max_digits=30, decimal_places=20)]
ExecutionRate = Annotated[Decimal, Field(gt=0, max_digits=32, decimal_places=22)]
_execution_rate = TypeAdapter(ExecutionRate)
NonnegativeDecimal = Annotated[Decimal, Field(ge=0, max_digits=30, decimal_places=20)]
Symbol = Annotated[str, Field(max_length=32)]
Code = Annotated[str, Field(max_length=32)]
ShortText = Annotated[str, Field(max_length=200)]
Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")]
MAX_CSV_LENGTH = 2_000_000
RecordDate = Annotated[CalendarDate, Field(ge=CalendarDate(1900, 1, 1))]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TransactionInput(Record):
    date: RecordDate
    type: TransactionType
    name: ShortText = ""
    ticker: Symbol = ""
    isin: Code = ""
    exchange: Code = ""
    asset_type: ShortText = ""
    sector: ShortText = ""
    country: ShortText = ""
    currency: QuoteCurrency = "EUR"
    quantity: NonnegativeDecimal = Decimal(0)
    price: NonnegativeDecimal = Decimal(0)
    amount: NonnegativeDecimal = Decimal(0)
    fee: NonnegativeDecimal = Decimal(0)
    tax: NonnegativeDecimal = Decimal(0)
    fx_rate: ExecutionRate | None = None
    broker: ShortText = ""
    notes: Annotated[str, Field(max_length=2_000)] = ""
    status: Literal["confirmed", "estimated"] = "confirmed"
    # Buys paid with new money (an implicit deposit of the cost) or sells whose proceeds
    # leave the portfolio (an implicit withdrawal), instead of moving the cash balance.
    external_cash: bool = False

    @field_validator("ticker", "isin", "exchange", mode="before")
    @classmethod
    def uppercase_codes(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("quantity", "price", "amount", "fee", "tax", mode="before")
    @classmethod
    def blank_decimal_as_zero(cls, value):
        return Decimal(0) if value is None or value == "" else value

    @field_validator("fx_rate", mode="before")
    @classmethod
    def blank_rate_as_null(cls, value):
        return None if value == "" else value

    @field_validator("external_cash", mode="before")
    @classmethod
    def blank_flag_as_false(cls, value):
        return False if value is None or (isinstance(value, str) and not value.strip()) else value

    @model_validator(mode="after")
    def validate_transaction(self):
        if self.status == "estimated" and self.type != "dividend":
            raise ValueError("Only dividends can be marked estimated.")
        if self.type in {"buy", "sell", "split", "dividend"} and not (self.ticker or self.isin):
            raise ValueError("Enter a ticker or ISIN for this transaction.")
        if self.type in {"buy", "sell"} and (self.quantity == 0 or self.price == 0):
            raise ValueError("Enter a positive quantity and price.")
        if self.type == "split" and self.quantity == 0:
            raise ValueError("Enter a positive split factor.")
        if self.type in {"deposit", "withdrawal", "dividend", "fee"} and self.amount == 0:
            raise ValueError("Enter a positive gross amount.")
        if self.type == "dividend" and self.tax + self.fee > self.amount:
            raise ValueError("Withholding and fees cannot exceed the gross dividend.")
        if self.fx_rate is not None and self.currency == "EUR" and self.fx_rate != 1:
            raise ValueError("The EUR exchange rate must equal 1.")
        if self.type not in {"buy", "sell"}:
            self.external_cash = False
        return self


class TransactionWrite(TransactionInput):
    fx_units_per_eur: ExecutionRate | None = None

    @model_validator(mode="after")
    def convert_fx_pair(self):
        if self.fx_units_per_eur is None:
            return self
        if self.fx_rate is not None:
            raise ValueError("Provide only one execution FX rate.")
        if self.currency == "EUR" or self.type == "split" or self.status == "estimated":
            raise ValueError("This transaction does not use a foreign currency pair.")
        with localcontext() as context:
            context.prec = 68
            rate = (1 / self.fx_units_per_eur).quantize(Decimal("1e-22")).normalize()
        try:
            self.fx_rate = _execution_rate.validate_python(rate)
        except ValidationError:
            raise ValueError("The EUR currency pair rate is outside the supported range.") from None
        return self


class TransactionCreate(TransactionWrite):
    id: Identifier | None = None


class Transaction(TransactionInput):
    id: Identifier
    fx_date: RecordDate | None = None
    fx_source: ExecutionFxSource | None = None

    @model_validator(mode="after")
    def validate_fx_provenance(self):
        if self.fx_date is None and self.fx_source is None:
            return self
        if self.fx_rate is None or self.fx_date is None or self.fx_source is None:
            raise ValueError("Exchange-rate provenance requires a rate, date, and source.")
        age = (self.date - self.fx_date).days
        if not 0 <= age <= HISTORICAL_FX_MAX_AGE_DAYS:
            raise ValueError("The historical FX observation is outside the seven-day lookback.")
        if self.fx_source in {"execution", "identity"} and age:
            raise ValueError("An execution or identity rate must use the transaction date.")
        if self.fx_source == "identity" and self.currency != "EUR":
            raise ValueError("Only EUR transactions can store an identity EUR rate.")
        return self


class Price(Record):
    ticker: Symbol = Field(min_length=1)
    exchange: Code = ""
    date: RecordDate
    currency: QuoteCurrency
    price: NonnegativeDecimal
    source: Literal["manual", "demo", "twelvedata"] = "manual"
    observed_at: Annotated[int, Field(gt=0)] | None = None

    @field_validator("ticker", "exchange", mode="before")
    @classmethod
    def uppercase_codes(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class Rate(Record):
    date: RecordDate
    currency: Currency
    rate: PositiveDecimal
    source: Literal["manual", "ecb", "demo", "twelvedata"] = "manual"
    observed_at: Annotated[int, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def validate_eur_rate(self):
        if self.currency == "EUR" and self.rate != 1:
            raise ValueError("The EUR exchange rate must equal 1.")
        return self


class Settings(Record):
    base_currency: Currency = "EUR"
    cost_basis: Literal["fifo", "average"] = "fifo"
    benchmark_ticker: Symbol = ""
    benchmark_exchange: Code = ""
    theme: Literal["dark", "light", "system"] = "light"
    number_locale: Annotated[str, Field(pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,3}$")] = "en-IE"
    date_format: Literal["locale", "iso"] = "locale"
    provider: Literal["manual", "ecb"] = "ecb"
    stream_market_data: bool = False
    # Refresh quotes on the trading-hours schedule; off means only on request.
    auto_refresh: bool = True
    reduce_motion: bool = False
    # Icon colour per holding key (ticker@exchange), chosen in Holdings.
    asset_colors: Annotated[dict[str, Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]], Field(max_length=500)] = {}

    @field_validator("asset_colors")
    @classmethod
    def short_keys(cls, value):
        if any(len(key) > 80 for key in value):
            raise ValueError("Holding keys are at most 80 characters.")
        return value

    @field_validator("benchmark_ticker", "benchmark_exchange", mode="before")
    @classmethod
    def uppercase_codes(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class CsvInput(Record):
    model_config = ConfigDict(str_strip_whitespace=False)

    csv: Annotated[str, Field(min_length=1, max_length=MAX_CSV_LENGTH)]


class MappedCsv(CsvInput):
    mapping: Annotated[dict[str, str], Field(max_length=40)] = Field(default_factory=dict)


class RateRefresh(Record):
    start: RecordDate | None = None
    end: RecordDate | None = None


class MarketCredentials(Record):
    api_key: SecretStr

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
            raise ValueError("Enter a Twelve Data API key.")
        return SecretStr(key)


class MarketStreamingPreference(Record):
    enabled: bool


class Backup(Record):
    version: Literal[1]
    workspace: Workspace = "real"
    settings: Settings
    transactions: Annotated[list[Transaction], Field(max_length=100_000)]
    prices: Annotated[list[Price], Field(max_length=250_000)]
    rates: Annotated[list[Rate], Field(max_length=150_000)]
