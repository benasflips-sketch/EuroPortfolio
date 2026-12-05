"""Ledger mutations, historical execution-rate lookup, and undo/redo."""

from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import database
from .database import Book, ExchangeRate, HistoryEntry, LedgerRow
from .engine import validate_ledger
from .schemas import Settings, Transaction, TransactionInput


class LedgerConflict(ValueError):
    """A mutation conflicts with the existing book."""


def book_settings(book: Book | None) -> dict:
    return book.settings if book else Settings().model_dump(mode="json")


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
    return payload | {"total_value": format(total, "f")}


def historical_rates(session: Session, workspace: str) -> dict[tuple[str, str], str]:
    order = {"manual": 2, "demo": 1, "ecb": 0}
    records = sorted(session.scalars(select(ExchangeRate.payload).where(
        ExchangeRate.workspace == workspace
    )), key=lambda record: order[record["source"]])
    return {(record["currency"], record["date"]): record["rate"] for record in records}


def with_execution_rate(payload: dict, rates: dict[tuple[str, str], str]) -> dict:
    if payload["fx_rate"] is not None or payload["type"] == "split":
        return payload
    if payload["currency"] == "EUR":
        return payload | {"fx_rate": "1"}
    day = date.fromisoformat(payload["date"])
    for back in range(8):
        if day.toordinal() <= back:
            break
        rate = rates.get((payload["currency"], (day - timedelta(days=back)).isoformat()))
        if rate is not None:
            return payload | {"fx_rate": rate}
    return payload


def transaction_payload(
    values: TransactionInput, *, tx_id: str | None = None,
    rates: dict[tuple[str, str], str] | None = None,
) -> dict:
    payload = values.model_dump(mode="json", exclude={"id"})
    record = Transaction(id=tx_id or uuid4().hex, **payload).model_dump(mode="json")
    return with_execution_rate(record, rates or {})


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
