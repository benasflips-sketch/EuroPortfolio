"""Ledger mutations, historical execution-rate lookup, and undo/redo."""

from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import database
from .database import Book, ExchangeRate, HistoryEntry, LedgerRow
from .engine import SOURCE_PRIORITY, validate_ledger
from .schemas import HISTORICAL_FX_MAX_AGE_DAYS, Settings, Transaction, TransactionInput

HistoricalRates = dict[tuple[str, str], dict]
FX_FIELDS = ("fx_rate", "fx_date", "fx_source")


class LedgerConflict(ValueError):
    """A mutation conflicts with the existing book."""


def book_settings(book: Book | None) -> dict:
    # Settings saved by an older version lack newer fields; fill them with their defaults.
    return Settings().model_dump(mode="json") | (book.settings if book else {})


def load_book(session: Session, workspace: str) -> Book:
    book = session.get(Book, workspace)
    if book is None:
        book = Book(workspace=workspace, settings=book_settings(None), history_cursor=0)
        session.add(book)
    return book


def display_transaction(payload: dict) -> dict:
    kind = payload["type"]
    quantity, price, amount, fee, tax = (
        Decimal(payload[key]) for key in ("quantity", "price", "amount", "fee", "tax")
    )
    with localcontext() as context:
        context.prec = 68
        total = {
            "buy": -(quantity * price + fee),
            "sell": quantity * price - fee,
            "deposit": amount,
            "withdrawal": -amount,
            "fee": -amount,
            "dividend": amount - tax - fee,
            "split": Decimal(0),
        }[kind]
    if kind in {"buy", "sell"} and payload.get("external_cash") is True:
        total = Decimal(0)  # Paid with new money or withdrawn: the cash balance does not move.
    return {
        "fx_date": None, "fx_source": None, "external_cash": False, **payload, "total_value": format(total, "f"),
    }


def historical_rates(session: Session, workspace: str) -> HistoricalRates:
    records = sorted(session.scalars(select(ExchangeRate.payload).where(
        ExchangeRate.workspace == workspace
    )), key=lambda record: SOURCE_PRIORITY[record["source"]])
    return {(record["currency"], record["date"]): record for record in records}


def capture_execution_rate(payload: dict, rates: HistoricalRates) -> dict:
    if payload["type"] == "split":
        return payload
    day = date.fromisoformat(payload["date"])
    if payload["currency"] == "EUR":
        return payload | {"fx_rate": "1", "fx_date": payload["date"], "fx_source": "identity"}
    if payload["fx_rate"] is not None:
        return payload | {"fx_date": payload["date"], "fx_source": "execution"}
    if payload["status"] == "estimated":
        return payload
    pence = payload["currency"] == "GBX"
    quote_currency = "GBP" if pence else payload["currency"]
    for back in range(HISTORICAL_FX_MAX_AGE_DAYS + 1):
        used_day = (day - timedelta(days=back)).isoformat()
        quote = rates.get((quote_currency, used_day))
        if quote is not None:
            rate = quote["rate"]
            if pence:
                # Shifting the decimal exponent preserves the entire manual observation.
                with localcontext() as context:
                    context.prec = 32
                    rate = format(Decimal(rate).scaleb(-2), "f")
            return payload | {"fx_rate": rate, "fx_date": used_day, "fx_source": quote["source"]}
    return payload


def transaction_payload(
    values: TransactionInput, *, tx_id: str | None = None,
    rates: HistoricalRates | None = None, previous: dict | None = None,
) -> dict:
    payload = values.model_dump(mode="json", exclude={"id", "fx_units_per_eur"})
    record = Transaction(id=tx_id or uuid4().hex, **payload).model_dump(mode="json")
    if isinstance(values, Transaction):
        # A re-imported snapshot can have legacy, absent provenance intentionally.
        return record
    if previous is not None and _unchanged_fx(values, previous):
        record = {key: value for key, value in record.items() if key not in FX_FIELDS}
        return record | {key: previous[key] for key in FX_FIELDS if key in previous}
    return capture_execution_rate(record, rates or {})


def _unchanged_fx(values: TransactionInput, previous: dict) -> bool:
    if values.date.isoformat() != previous["date"] or values.currency != previous["currency"]:
        return False
    prior_rate = previous.get("fx_rate")
    if values.fx_rate is not None:
        return prior_rate is not None and values.fx_rate == Decimal(prior_rate)
    if prior_rate is not None:
        return True
    return values.status == previous["status"] and values.type == previous["type"]


def next_change(session: Session, workspace: str, cursor: int) -> bool:
    return session.get(HistoryEntry, (workspace, cursor + 1)) is not None


def _apply(
    session: Session, workspace: str, before: list[dict], after: list[dict],
) -> None:
    records = {row.id: database.snapshot(row) for row in database.ledger(session, workspace)}
    removed = {row["payload"]["id"] for row in before}
    candidate = {tx_id: item for tx_id, item in records.items() if tx_id not in removed}
    for item in after:
        tx_id = item["payload"]["id"]
        if tx_id in candidate:
            raise LedgerConflict("A transaction with this ID already exists.")
        candidate[tx_id] = item
    ordered = sorted(candidate.values(), key=lambda item: item["position"])
    try:
        validate_ledger([row["payload"] for row in ordered])
    except ValueError as error:
        raise LedgerConflict(str(error)) from error

    new_ids = {row["payload"]["id"] for row in after}
    for tx_id in removed - new_ids:
        session.delete(session.get(LedgerRow, (workspace, tx_id)))
    for row in after:
        tx_id = row["payload"]["id"]
        current = session.get(LedgerRow, (workspace, tx_id))
        if current is None:
            session.add(LedgerRow(workspace=workspace, id=tx_id, **row))
        else:
            current.payload = row["payload"]
            current.position = row["position"]


def apply_change(session: Session, workspace: str, before: list[dict], after: list[dict]) -> None:
    _apply(session, workspace, before, after)
    book = load_book(session, workspace)
    session.execute(delete(HistoryEntry).where(
        HistoryEntry.workspace == workspace, HistoryEntry.sequence > book.history_cursor
    ))
    book.history_cursor += 1
    session.add(HistoryEntry(
        workspace=workspace, sequence=book.history_cursor, before=before, after=after
    ))


def move_history(session: Session, workspace: str, *, redo: bool) -> None:
    book = load_book(session, workspace)
    sequence = book.history_cursor + int(redo)
    entry = session.get(HistoryEntry, (workspace, sequence))
    if entry is None:
        raise LedgerConflict("There is no transaction change to redo." if redo else
                             "There is no transaction change to undo.")
    if redo:
        _apply(session, workspace, entry.before, entry.after)
        book.history_cursor += 1
    else:
        _apply(session, workspace, entry.after, entry.before)
        book.history_cursor -= 1


ONE_DAY = timedelta(days=1)


def ecb_default_start(transactions: list[dict], end: date) -> date:
    """Cover dates needed by holdings, the reporting currency and benchmarks."""
    oldest = min(
        (date.fromisoformat(row["date"]) for row in transactions if row["status"] == "confirmed"),
        default=end,
    )
    first = min(oldest, end - timedelta(days=365)) - timedelta(days=7)
    return first.replace(day=1)


def pending_rate_range(
    coverage: dict | None, start: date, end: date, now: datetime,
) -> tuple[date, date] | None:
    coverage = coverage or {}
    available = [
        (date.fromisoformat(first), date.fromisoformat(last))
        for first, last in coverage.get("historical", ())
    ]
    recent = coverage.get("recent")
    if recent and now - datetime.fromisoformat(recent["retrieved_at"]) < timedelta(hours=4):
        available.append((date.fromisoformat(recent["start"]), date.fromisoformat(recent["end"])))
    missing = []
    cursor = start
    for first, last in sorted(available):
        if last < cursor:
            continue
        if first > end:
            break
        if first > cursor:
            missing.append((cursor, first - ONE_DAY))
        cursor = last + ONE_DAY
        if cursor > end:
            break
    if cursor <= end:
        missing.append((cursor, end))
    # One upstream request covers the missing dates, including any gaps.
    return (missing[0][0], missing[-1][1]) if missing else None


def rate_coverage(coverage: dict | None, start: date, end: date, now: datetime) -> dict:
    """Keep finalized ranges durable and refresh unsettled dates periodically."""
    coverage = coverage or {}
    historical = [tuple(interval) for interval in coverage.get("historical", ())]
    stable_through = now.date() - timedelta(days=3)
    if start <= stable_through:
        historical.append((start.isoformat(), min(end, stable_through).isoformat()))
    merged: list[tuple[str, str]] = []
    for first, last in sorted(historical):
        if merged and date.fromisoformat(first) <= date.fromisoformat(merged[-1][1]) + ONE_DAY:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))
    recent = coverage.get("recent")
    if end > stable_through:
        recent = {
            "start": max(start, stable_through + ONE_DAY).isoformat(),
            "end": end.isoformat(),
            "retrieved_at": now.isoformat(),
        }
    return {"historical": merged, "recent": recent}
