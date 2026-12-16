"""Local EuroPortfolio API and distribution entry point."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import delete

from . import database
from .csv_io import export_transactions, parse_prices, parse_transactions
from .database import (
    Book,
    Close,
    Database,
    ExchangeRate,
    HistoryEntry,
    LedgerRow,
    MarketConnection,
)
from .demo import BENCHMARK, demo_records
from .dividends import demo_rows as demo_dividend_rows
from .dividends import forecast as dividend_forecast
from .engine import analyze, unfunded_purchases, validate_ledger
from .ledger import (
    LedgerConflict,
    apply_change,
    book_settings,
    display_transaction,
    ecb_default_start,
    historical_rates,
    load_book,
    move_history,
    next_change,
    pending_rate_range,
    rate_coverage,
    transaction_payload,
)
from .market import MarketData, MarketDisconnected, MarketRefreshBusy
from .providers import (
    ECBProvider,
    ExchangeRateProvider,
    ProviderUnavailable,
    QuoteUnavailable,
    TwelveDataProvider,
)
from .schedule import market_sessions
from .schemas import (
    Backup,
    CsvInput,
    Identifier,
    MappedCsv,
    MarketCredentials,
    MarketStreamingPreference,
    Price,
    Rate,
    RateRefresh,
    Settings,
    TransactionCreate,
    TransactionWrite,
    Workspace,
)
from .stream import MarketStream

SEARCH_CACHE_SECONDS = 24 * 60 * 60
SEARCH_CACHE_SIZE = 256
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
DEV_PORTS = frozenset({3000, 5173, 8000, 8010})
MAX_BODY_BYTES = 90_000_000
FIRST_ECB_DATE = date(1999, 1, 4)
DIST_ROOT = database.PROJECT_ROOT / "frontend" / "dist"


def network_location(value: str) -> tuple[str | None, int | None, str]:
    try:
        parts = urlsplit(value)
        if parts.username is not None or parts.path or parts.query or parts.fragment:
            return None, None, ""
        return parts.hostname, parts.port, parts.netloc.lower()
    except ValueError:
        return None, None, ""


def create_app(
    db_path: str | Path | None = None, provider: ExchangeRateProvider | None = None,
    quote_provider: TwelveDataProvider | None = None,
) -> FastAPI:
    db = Database(db_path)
    exchange_provider = provider or ECBProvider()
    market = MarketData(db, quote_provider or TwelveDataProvider())
    stream = MarketStream(market)
    search_cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
    search_provider = market.provider
    refresh_lock = Lock()
    last_attempt = float("-inf")
    extra_hosts = {
        host.strip().lower().strip("[]")
        for host in os.environ.get("EUROPORTFOLIO_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    allowed_hosts = LOCAL_HOSTS | extra_hosts

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        db.initialize()
        stream_task = asyncio.create_task(stream.run())
        try:
            yield
        finally:
            stream_task.cancel()
            with suppress(asyncio.CancelledError):
                await stream_task
            db.engine.dispose()

    app = FastAPI(
        title="EuroPortfolio", version="0.1.0", lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url="/api/openapi.json",
        telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False},
    )
    api = APIRouter(prefix="/api")

    @app.middleware("http")
    async def require_local_request(request: Request, call_next):
        host, _, authority = network_location("//" + request.headers.get("host", ""))
        if host not in allowed_hosts:
            response = JSONResponse({"detail": "This host is not allowed."}, status_code=400)
        elif request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            origin_host, origin_port, origin_authority = network_location(origin or "")
            is_dev_origin = (
                host in LOCAL_HOSTS and origin_host in LOCAL_HOSTS and origin_port in DEV_PORTS
            )
            cross_site = request.headers.get("sec-fetch-site") == "cross-site"
            unsafe_origin = origin is not None and origin_authority != authority and not is_dev_origin
            content_length = request.headers.get("content-length", "0")
            if (
                unsafe_origin or (cross_site and not is_dev_origin)
                or (origin is not None and not origin.startswith(("http://", "https://")))
            ):
                response = JSONResponse(
                    {"detail": "Cross-origin changes are not allowed."}, status_code=403,
                )
            elif not content_length.isascii() or not content_length.isdecimal():
                response = JSONResponse({"detail": "Invalid content length."}, status_code=400)
            elif len(content_length) > 10 or int(content_length) > MAX_BODY_BYTES:
                response = JSONResponse({"detail": "The request is too large."}, status_code=413)
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def request_validation(_: Request, error: RequestValidationError):
        detail = [
            {"loc": list(issue["loc"]), "msg": issue["msg"], "type": issue["type"]}
            for issue in error.errors()
        ]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.exception_handler(LedgerConflict)
    async def ledger_conflict(_: Request, error: LedgerConflict):
        return JSONResponse({"detail": str(error)}, status_code=409)

    def prepare(workspace: Workspace) -> None:
        if workspace != "demo":
            return
        with db.session() as session:
            if session.get(Book, "demo"):
                return
        with db.session(write=True) as session:
            if session.get(Book, "demo"):
                return
            settings = Settings(
                benchmark_ticker=BENCHMARK.ticker, benchmark_exchange=BENCHMARK.exchange,
                provider="manual",
            )
            session.add(Book(workspace="demo", settings=settings.model_dump(mode="json"),
                             history_cursor=0))
            transactions, prices, rates = demo_records(date.today())
            session.add_all(
                LedgerRow(id=tx["id"], workspace="demo", position=index, payload=tx)
                for index, tx in enumerate(transactions)
            )
            database.upsert_market_records(session, "demo", Close, prices)
            database.upsert_market_records(session, "demo", ExchangeRate, rates)

    @api.get("/health")
    def health():
        return {"ok": True}

    @api.get("/portfolio")
    def portfolio(workspace: Workspace = "real"):
        prepare(workspace)
        with db.session() as session:
            book = session.get(Book, workspace)
            settings = book_settings(book)
            transactions = [row.payload for row in database.ledger(session, workspace)]
            prices = database.prices(session, workspace)
            rates = database.rates(session, workspace)
            can_undo = book is not None and book.history_cursor > 0
            can_redo = book is not None and next_change(session, workspace, book.history_cursor)
            connection = session.get(MarketConnection, workspace)
            market_data = market.status(connection)
            market_data["stream"] = stream.public_status(connection, settings.get("stream_market_data", False))
        calculations = analyze(transactions, prices, rates, settings)
        as_of = calculations["summary"]["as_of"]
        if workspace == "demo":
            dividend_rows, dividend_status = demo_dividend_rows(transactions, calculations["holdings"], as_of), "available"
        else:
            dividend_rows, dividend_status = market.dividend_cache(workspace)
            if dividend_status == "pending" and not any(row["ticker"] and row["exchange"] for row in calculations["holdings"]):
                dividend_status = "available"  # Nothing to look up, so there is simply nothing upcoming.
        return jsonable_encoder({
            **calculations, "settings": settings, "workspace": workspace,
            "transactions": [display_transaction(tx) for tx in transactions],
            "prices": prices, "rates": rates, "can_undo": can_undo, "can_redo": can_redo,
            "market_data": market_data,
            "markets": market_sessions(row["exchange"] for row in calculations["holdings"]),
            "dividend_forecast": dividend_forecast(calculations["holdings"], dividend_rows, as_of, dividend_status),
        }, custom_encoder={Decimal: str})

    @api.post("/transactions", status_code=201)
    def create_transaction(values: TransactionCreate, workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            payload = transaction_payload(
                values, tx_id=values.id, rates=historical_rates(session, workspace),
            )
            position = database.next_position(session, workspace)
            apply_change(session, workspace, [], [{"position": position, "payload": payload}])
        return display_transaction(payload)

    @api.put("/transactions/{tx_id}")
    def update_transaction(
        tx_id: Identifier, values: TransactionWrite, workspace: Workspace = "real",
    ):
        prepare(workspace)
        with db.session(write=True) as session:
            row = session.get(LedgerRow, (workspace, tx_id))
            if row is None:
                raise HTTPException(404, "Transaction not found.")
            payload = transaction_payload(
                values, tx_id=tx_id, rates=historical_rates(session, workspace),
                previous=row.payload,
            )
            if row.payload != payload:
                apply_change(
                    session, workspace, [database.snapshot(row)],
                    [{"position": row.position, "payload": payload}],
                )
        return display_transaction(payload)

    @api.delete("/transactions/{tx_id}")
    def delete_transaction(tx_id: Identifier, workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            row = session.get(LedgerRow, (workspace, tx_id))
            if row is None:
                raise HTTPException(404, "Transaction not found.")
            apply_change(session, workspace, [database.snapshot(row)], [])
        return {"ok": True}

    @api.post("/transactions/fund-purchases")
    def fund_purchases(workspace: Workspace = "real"):
        """Mark buys recorded without a deposit as paid with new money, as one undoable change."""
        prepare(workspace)
        with db.session(write=True) as session:
            rows = list(database.ledger(session, workspace))
            unfunded = set(unfunded_purchases([row.payload for row in rows]))
            changed = [row for row in rows if row.id in unfunded]
            if changed:
                apply_change(
                    session, workspace, [database.snapshot(row) for row in changed],
                    [{"position": row.position, "payload": row.payload | {"external_cash": True}} for row in changed],
                )
        return {"updated": len(changed)}

    @api.post("/transactions/undo")
    def undo(workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            move_history(session, workspace, redo=False)
        return {"ok": True}

    @api.post("/transactions/redo")
    def redo(workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            move_history(session, workspace, redo=True)
        return {"ok": True}

    @api.get("/transactions/csv")
    def transaction_csv(workspace: Workspace = "real"):
        prepare(workspace)
        with db.session() as session:
            rows = [row.payload for row in database.ledger(session, workspace)]
        return Response(
            export_transactions(rows), media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="europortfolio-{workspace}.csv"'},
        )

    @api.post("/transactions/import/preview")
    def import_preview(data: MappedCsv, workspace: Workspace = "real"):
        prepare(workspace)
        with db.session() as session:
            existing = [row.payload for row in database.ledger(session, workspace)]
            rates = historical_rates(session, workspace)
        try:
            preview, _ = parse_transactions(data, existing, rates)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return preview

    @api.post("/transactions/import")
    def import_transactions(data: MappedCsv, workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            existing = [row.payload for row in database.ledger(session, workspace)]
            try:
                preview, accepted = parse_transactions(
                    data, existing, historical_rates(session, workspace),
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from error
            if accepted:
                start = database.next_position(session, workspace)
                new_rows = [
                    {"position": position, "payload": row}
                    for position, row in enumerate(accepted, start)
                ]
                apply_change(session, workspace, [], new_rows)
        return preview

    @api.put("/settings")
    def save_settings(settings: Settings, workspace: Workspace = "real"):
        prepare(workspace)
        with db.session(write=True) as session:
            book = load_book(session, workspace)
            book.settings = settings.model_dump(mode="json")
        return settings

    @api.put("/prices")
    def save_price(price: Price, workspace: Workspace = "real"):
        prepare(workspace)
        record = price.model_copy(update={"source": "manual", "observed_at": None}).model_dump(mode="json", exclude_none=True)
        with db.session(write=True) as session:
            database.upsert_market_records(session, workspace, Close, [record])
        return record

    def require_real_market(workspace: Workspace) -> None:
        if workspace != "real":
            raise HTTPException(409, "The demo uses fictional prices and exchange rates.")

    @api.put("/market-data/connection")
    def connect_market(values: MarketCredentials, workspace: Workspace = "real"):
        require_real_market(workspace)
        return market.configure(values.api_key.get_secret_value())

    @api.delete("/market-data/connection")
    def disconnect_market(workspace: Workspace = "real"):
        require_real_market(workspace)
        return market.configure(None)

    @api.post("/market-data/refresh")
    def refresh_market(workspace: Workspace = "real"):
        require_real_market(workspace)
        try:
            return market.refresh()
        except MarketDisconnected as error:
            raise HTTPException(409, str(error)) from error
        except MarketRefreshBusy as error:
            raise HTTPException(429, str(error)) from error

    @api.post("/dividends/refresh")
    def refresh_dividends(workspace: Workspace = "real"):
        require_real_market(workspace)
        with db.session() as session:
            transactions = [row.payload for row in database.ledger(session, workspace)]
            settings = book_settings(session.get(Book, workspace))
            prices, rates = database.prices(session, workspace), database.rates(session, workspace)
        holdings = analyze(transactions, prices, rates, settings)["holdings"]
        try:
            return market.refresh_dividends(holdings)
        except MarketDisconnected as error:
            raise HTTPException(409, str(error)) from error
        except MarketRefreshBusy as error:
            raise HTTPException(429, str(error)) from error

    @api.get("/market-data/search")
    def search_listings(q: str = Query(min_length=1, max_length=64), workspace: Workspace = "real"):
        require_real_market(workspace)
        query = " ".join(q.split())
        if not query:
            raise HTTPException(422, "Enter a company name, ticker or ISIN.")
        with db.session() as session:
            connection = session.get(MarketConnection, workspace)
            if connection is None:
                raise HTTPException(409, "Connect a Twelve Data API key in Settings to search for stocks.")
            revision, key = connection.revision, connection.api_key
        cache_key = revision, query.casefold()
        cached = search_cache.get(cache_key)
        if cached and monotonic() - cached[0] < SEARCH_CACHE_SECONDS:
            return cached[1]
        try:
            market.planner.spend(1, datetime.now(UTC))
            matches = search_provider.search(key, query)
        except QuoteUnavailable as error:
            raise HTTPException(502, str(error)) from error
        if len(search_cache) >= SEARCH_CACHE_SIZE:
            search_cache.pop(next(iter(search_cache)))
        search_cache[cache_key] = monotonic(), matches
        return matches

    @api.get("/market-data/stream")
    def stream_status(workspace: Workspace = "real"):
        require_real_market(workspace)
        with db.session() as session:
            settings = book_settings(session.get(Book, workspace))
            return stream.public_status(
                session.get(MarketConnection, workspace), settings.get("stream_market_data", False),
            )

    @api.put("/market-data/stream")
    def set_market_stream(values: MarketStreamingPreference, workspace: Workspace = "real"):
        require_real_market(workspace)
        with db.session(write=True) as session:
            connection = session.get(MarketConnection, workspace)
            if values.enabled and connection is None:
                raise HTTPException(409, "Connect a Twelve Data API key before enabling streaming.")
            book = load_book(session, workspace)
            book.settings = book_settings(book) | {"stream_market_data": values.enabled}
            return stream.public_status(connection, values.enabled)

    @api.post("/prices/import")
    def import_prices(data: CsvInput, workspace: Workspace = "real"):
        prepare(workspace)
        try:
            records = {database.price_key(record): record for record in parse_prices(data.csv)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        with db.session(write=True) as session:
            database.upsert_market_records(session, workspace, Close, list(records.values()))
        return {"count": len(records)}

    @api.put("/rates")
    def save_rate(rate: Rate, workspace: Workspace = "real"):
        prepare(workspace)
        record = rate.model_copy(update={"source": "manual", "observed_at": None}).model_dump(mode="json", exclude_none=True)
        with db.session(write=True) as session:
            database.upsert_market_records(session, workspace, ExchangeRate, [record])
        return record

    @api.post("/rates/refresh")
    def refresh_rates(values: RateRefresh | None = None, workspace: Workspace = "real"):
        nonlocal last_attempt
        if workspace == "demo":
            raise HTTPException(409, "The demo uses fictional exchange rates.")
        values = values or RateRefresh()
        now = datetime.now(UTC)
        end = values.end or now.date()
        if not FIRST_ECB_DATE <= end <= now.date():
            raise HTTPException(422, "Choose dates from 1999-01-04 through today.")
        with db.session() as session:
            book = session.get(Book, workspace)
            if book_settings(book)["provider"] != "ecb":
                raise HTTPException(409, "Select the ECB exchange-rate provider in Settings.")
            if values.start is None:
                transactions = [row.payload for row in database.ledger(session, workspace)]
                start = max(FIRST_ECB_DATE, ecb_default_start(transactions, end))
            else:
                start = values.start
            if not FIRST_ECB_DATE <= start <= end:
                raise HTTPException(422, "Choose dates from 1999-01-04 through today.")
            pending = pending_rate_range(book.fx_coverage if book else None, start, end, now)
            if pending is None:
                return {"count": 0, "cached": True}
        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(429, "An exchange-rate refresh is already running.",
                                headers={"Retry-After": "30"})
        try:
            elapsed = monotonic() - last_attempt
            if elapsed < 30:
                raise HTTPException(429, "Wait before requesting another exchange-rate refresh.",
                                    headers={"Retry-After": str(30 - int(elapsed))})
            last_attempt = monotonic()
            try:
                records = exchange_provider.fetch(*pending)
            except ProviderUnavailable as error:
                raise HTTPException(503, str(error)) from error
            payloads = [record.model_dump(mode="json") for record in records]
            with db.session(write=True) as session:
                book = load_book(session, workspace)
                if book_settings(book)["provider"] != "ecb":
                    raise HTTPException(409, "Select the ECB exchange-rate provider in Settings.")
                database.upsert_market_records(session, workspace, ExchangeRate, payloads)
                book.fx_coverage = rate_coverage(book.fx_coverage, *pending, now)
            return {"count": len(payloads), "cached": False}
        finally:
            refresh_lock.release()

    @api.get("/backup")
    def create_backup(workspace: Workspace = "real"):
        prepare(workspace)
        with db.session() as session:
            return JSONResponse({
                "version": 1, "workspace": workspace,
                "settings": book_settings(session.get(Book, workspace)),
                "transactions": [row.payload for row in database.ledger(session, workspace)],
                "prices": database.prices(session, workspace),
                "rates": database.rates(session, workspace),
            }, headers={
                "Content-Disposition": f'attachment; filename="europortfolio-{workspace}.json"',
            })

    @api.post("/restore")
    def restore_backup(backup: Backup, workspace: Workspace = "real"):
        if backup.workspace != workspace:
            raise HTTPException(422, "Restore a backup to its original real or demo workspace.")
        data = backup.model_dump(mode="json")
        transactions, prices, rates = data["transactions"], data["prices"], data["rates"]
        if workspace == "real" and any(item["source"] == "demo" for item in [*prices, *rates]):
            raise HTTPException(422, "Fictional market data belongs in the demo workspace.")
        if (
            len({tx["id"] for tx in transactions}) != len(transactions)
            or len({database.price_key(price) for price in prices}) != len(prices)
            or len({database.rate_key(rate) for rate in rates}) != len(rates)
        ):
            raise HTTPException(422, "The backup contains duplicate record identifiers.")
        try:
            validate_ledger(transactions)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        with db.session(write=True) as session:
            book = load_book(session, workspace)
            for table in (LedgerRow, Close, ExchangeRate, HistoryEntry):
                session.execute(delete(table).where(table.workspace == workspace))
            session.add_all(
                LedgerRow(id=tx["id"], workspace=workspace, position=index, payload=tx)
                for index, tx in enumerate(transactions)
            )
            database.upsert_market_records(session, workspace, Close, prices)
            database.upsert_market_records(session, workspace, ExchangeRate, rates)
            book.settings = data["settings"]
            book.history_cursor = 0
            book.fx_coverage = None
        return {"ok": True}

    app.include_router(api)

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "API route not found.")
        resolved = (DIST_ROOT / path).resolve()
        if not resolved.is_relative_to(DIST_ROOT):
            raise HTTPException(404)
        if path and resolved.is_file():
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if (
                path.startswith("assets/")
            ) else {"Cache-Control": "no-cache"}
            return FileResponse(resolved, headers=headers)
        index = DIST_ROOT / "index.html"
        if index.is_file() and not Path(path).suffix:
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        if not path:
            return JSONResponse(
                {"detail": "The frontend build is absent. Start Vite or build the frontend."},
                status_code=503,
            )
        raise HTTPException(404)

    return app


app = create_app()
