"""SQLite storage and transaction boundaries.

Monetary fields are serialized as decimal strings, so SQLite's type affinity
never rounds them through binary floating point. Ledger order within a day is
the insertion order, including after undo, redo, and restoration.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    func,
    select,
)
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Base(DeclarativeBase):
    pass


class Book(Base):
    __tablename__ = "books"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    settings: Mapped[dict] = mapped_column(JSON)
    history_cursor: Mapped[int] = mapped_column(Integer, default=0)
    fx_coverage: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class LedgerRow(Base):
    __tablename__ = "ledger"
    __table_args__ = (UniqueConstraint("workspace", "position"),)

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)


class Close(Base):
    __tablename__ = "prices"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    exchange: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class MarketConnection(Base):
    __tablename__ = "market_connection"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    revision: Mapped[str] = mapped_column(String)
    api_key: Mapped[str] = mapped_column(String)


class ExchangeRate(Base):
    __tablename__ = "rates"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    currency: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)


class DividendCache(Base):
    """Provider dividend dates per listing, refreshed weekly because each lookup is costly."""

    __tablename__ = "dividend_cache"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    exchange: Mapped[str] = mapped_column(String, primary_key=True)
    fetched_on: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    payload: Mapped[list] = mapped_column(JSON)


class HistoryEntry(Base):
    __tablename__ = "ledger_history"

    workspace: Mapped[str] = mapped_column(String, primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    before: Mapped[list[dict]] = mapped_column(JSON)
    after: Mapped[list[dict]] = mapped_column(JSON)


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get(
            "EUROPORTFOLIO_DB", PROJECT_ROOT / "data" / "europortfolio.sqlite3"
        )).expanduser().resolve()
        self.engine = create_engine(
            URL.create("sqlite", database=str(self.path)),
            connect_args={"timeout": 15},
            hide_parameters=True,
        )

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.touch(mode=0o600, exist_ok=True)
        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Session]:
        with Session(self.engine) as session:
            session.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            yield session
            if write:
                session.commit()


def ledger(session: Session, workspace: str) -> list[LedgerRow]:
    return list(session.scalars(
        select(LedgerRow)
        .where(LedgerRow.workspace == workspace)
        .order_by(LedgerRow.position)
    ))


def next_position(session: Session, workspace: str) -> int:
    latest = session.scalar(select(func.max(LedgerRow.position)).where(
        LedgerRow.workspace == workspace
    ))
    return 0 if latest is None else latest + 1


def prices(session: Session, workspace: str) -> list[dict]:
    return list(session.scalars(
        select(Close.payload).where(Close.workspace == workspace)
        .order_by(Close.date, Close.ticker, Close.exchange)
    ))


def rates(session: Session, workspace: str) -> list[dict]:
    return list(session.scalars(
        select(ExchangeRate.payload).where(ExchangeRate.workspace == workspace)
        .order_by(ExchangeRate.date, ExchangeRate.currency, ExchangeRate.source)
    ))


def price_key(record: dict) -> tuple[str, str, str]:
    return record["ticker"], record["exchange"], record["date"]


def rate_key(record: dict) -> tuple[str, str, str]:
    return record["currency"], record["date"], record["source"]


def upsert_market_records(
    session: Session, workspace: str, table: type[Close] | type[ExchangeRate], records: list,
    *, provider_updates: bool = False,
) -> int:
    from sqlalchemy.dialects.sqlite import insert

    if table is Close:
        keys = ("workspace", "ticker", "exchange", "date")
    else:
        keys = ("workspace", "currency", "date", "source")

    updated = 0
    for offset in range(0, len(records), 200):
        batch = records[offset:offset + 200]
        rows = [
            {"workspace": workspace, "payload": record} | {
                key: record[key] for key in keys if key != "workspace"
            }
            for record in batch
        ]
        statement = insert(table).values(rows)
        condition = None
        if provider_updates:
            previous = func.coalesce(table.payload["observed_at"].as_integer(), 0)
            incoming = func.coalesce(statement.excluded.payload["observed_at"].as_integer(), 0)
            condition = incoming >= previous
            if table is Close:
                condition = condition & (Close.payload["source"].as_string() == "twelvedata")
        result = session.execute(statement.on_conflict_do_update(
            index_elements=keys, set_={"payload": statement.excluded.payload},
            where=condition,
        ))
        updated += result.rowcount
    return updated


def snapshot(row: LedgerRow) -> dict[str, Any]:
    return {"position": row.position, "payload": row.payload}
