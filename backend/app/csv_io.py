"""CSV mapping, validation, duplicate checks, and safe export."""

import csv
from collections import Counter
from decimal import Decimal
from io import StringIO

from pydantic import ValidationError

from .engine import validate_ledger
from .ledger import HistoricalRates, display_transaction, transaction_payload
from .schemas import MappedCsv, Price, Transaction, TransactionInput

TRANSACTION_FIELDS = tuple(field for field in Transaction.model_fields if field != "id")
PROVENANCE_FIELDS = frozenset({"fx_date", "fx_source"})
NUMBER_FIELDS = frozenset({"quantity", "price", "amount", "fee", "tax", "fx_rate"})
DUPLICATE_FIELDS = (
    "date", "type", "ticker", "exchange", "isin", "currency", "quantity",
    "price", "amount", "fee", "tax", "broker", "status",
)
UNSAFE_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")
EXPORT_MARKER = "europortfolio_csv_v1"
MAX_TRANSACTION_ROWS = 5_000
MAX_PRICE_ROWS = 20_000


def csv_rows(text: str, maximum: int) -> tuple[list[str], list[tuple[int, dict]]]:
    try:
        reader = csv.reader(StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
        header = [column.strip() for column in next(reader, [])]
        if not header or any(not column for column in header) or len(set(header)) != len(header):
            raise ValueError("CSV headers must be present, non-empty, and unique.")
        if len(header) > 100:
            raise ValueError("The CSV is limited to 100 columns.")
        records = []
        for number, values in enumerate(reader, 2):
            if number > maximum + 1:
                raise ValueError(f"The CSV is limited to {maximum:,} rows per import.")
            if not any(value.strip() for value in values):
                continue
            if len(values) != len(header):
                raise ValueError(f"CSV row {number} has {len(values)} cells; expected {len(header)}.")
            records.append((number, dict(zip(header, values))))
        return header, records
    except csv.Error as error:
        raise ValueError("The CSV is malformed or contains an oversized cell.") from error


def _field_errors(error: ValidationError) -> list[str]:
    return [
        f"{'.'.join(map(str, issue['loc']))}: {issue['msg']}" if issue["loc"] else
        issue["msg"].removeprefix("Value error, ")
        for issue in error.errors(include_url=False, include_context=False, include_input=False)
    ]


def _fingerprint(payload: dict, fields: tuple[str, ...]) -> tuple:
    parts = []
    for field in fields:
        value = payload.get(field)
        if field == "external_cash":
            value = value is True
        parts.append(Decimal(value) if field in NUMBER_FIELDS and value is not None else value)
    return tuple(parts)


def _select_transactions(
    candidates: list[tuple[dict, dict, bool]], existing: list[dict],
    *, exported: bool, validate_subsets: bool = False,
) -> list[dict]:
    archive_counts = Counter(_fingerprint(record, TRANSACTION_FIELDS) for record in existing)
    economic_keys = {_fingerprint(record, DUPLICATE_FIELDS) for record in existing}
    rated_keys = {_fingerprint(record, (*DUPLICATE_FIELDS, "fx_rate")) for record in existing}
    selected_rows = set()
    working = existing.copy()
    # A same-day trade retains file order. Earlier buys can fund later sales
    # even when a broker lists newest trades first.
    ordered = (
        sorted(candidates, key=lambda candidate: candidate[1]["date"])
        if validate_subsets else candidates
    )
    for row, payload, explicit_fx in ordered:
        economic = _fingerprint(payload, DUPLICATE_FIELDS)
        rated = _fingerprint(payload, (*DUPLICATE_FIELDS, "fx_rate"))
        if exported:
            snapshot = _fingerprint(payload, TRANSACTION_FIELDS)
            row["duplicate"] = archive_counts[snapshot] > 0
            if row["duplicate"]:
                archive_counts[snapshot] -= 1
        elif explicit_fx:
            row["duplicate"] = rated in rated_keys
        else:
            row["duplicate"] = economic in economic_keys
        if row["duplicate"]:
            continue
        if validate_subsets:
            try:
                validate_ledger([*working, payload])
            except ValueError as error:
                row["errors"] = [str(error)]
                continue
        selected_rows.add(row["row"])
        working.append(payload)
        economic_keys.add(economic)
        rated_keys.add(rated)
    return [payload for row, payload, _ in candidates if row["row"] in selected_rows]


def parse_transactions(
    data: MappedCsv, existing: list[dict], rates: HistoricalRates,
) -> tuple[dict, list[dict]]:
    header, records = csv_rows(data.csv, MAX_TRANSACTION_ROWS)
    exported = EXPORT_MARKER in header
    mapping = dict(data.mapping) or {field: field for field in TRANSACTION_FIELDS if field in header}
    if exported:
        for field in PROVENANCE_FIELDS.intersection(header):
            mapping.setdefault(field, field)
    unknown = set(mapping) - set(TRANSACTION_FIELDS)
    if unknown:
        raise ValueError(f"Unknown transaction field: {min(unknown)}.")
    missing = {column for column in mapping.values() if column not in header}
    if missing:
        raise ValueError(f"CSV column not found: {min(missing)}.")
    if not {"date", "type"}.issubset(mapping):
        raise ValueError("Map the date and type columns before importing.")
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("Map each CSV column to a single transaction field.")

    rows = []
    candidates = []
    for number, values in records:
        row = {"row": number, "transaction": None, "errors": [], "duplicate": False}
        rows.append(row)
        fields = {}
        for field, column in mapping.items():
            value = values[column].strip()
            if value:
                if exported and field not in NUMBER_FIELDS and value.startswith("'"):
                    value = value[1:]
                fields[field] = value
        try:
            if exported or PROVENANCE_FIELDS & fields.keys():
                values = Transaction(id="csv", **fields)
            else:
                values = TransactionInput.model_validate(fields)
            payload = transaction_payload(values, rates=rates)
            row["transaction"] = display_transaction(payload)
            candidates.append((row, payload, "fx_rate" in fields))
        except ValidationError as error:
            row["errors"] = _field_errors(error)

    accepted = _select_transactions(candidates, existing, exported=exported)
    try:
        validate_ledger(existing + accepted)
    except ValueError:
        accepted = _select_transactions(candidates, existing, exported=exported, validate_subsets=True)

    return {"rows": rows, "valid_count": len(accepted)}, accepted


def parse_prices(text: str) -> list[dict]:
    header, records = csv_rows(text, MAX_PRICE_ROWS)
    if not {"ticker", "date", "currency", "price"}.issubset(header):
        raise ValueError("Price CSV requires ticker, date, currency, and price headers.")
    keys = {"ticker", "exchange", "date", "currency", "price"}
    prices = []
    for number, row in records:
        try:
            valid = Price.model_validate({key: value for key, value in row.items() if key in keys})
        except ValidationError as error:
            raise ValueError(f"Price CSV row {number}: {'; '.join(_field_errors(error))}") from error
        prices.append(valid.model_dump(mode="json"))
    return prices


def export_transactions(records: list[dict]) -> str:
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=[*TRANSACTION_FIELDS, EXPORT_MARKER])
    writer.writeheader()
    for payload in records:
        safe = {}
        for field in TRANSACTION_FIELDS:
            value = payload.get(field)
            if isinstance(value, str) and field not in NUMBER_FIELDS and value.startswith(
                (*UNSAFE_PREFIXES, "'"),
            ):
                value = "'" + value
            safe[field] = value
        writer.writerow(safe)
    return output.getvalue()
