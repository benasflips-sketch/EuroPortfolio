"""API integration tests against an isolated SQLite file."""

import asyncio
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from backend.app import providers, stream
from backend.app.ledger import pending_rate_range, rate_coverage
from backend.app.main import create_app
from backend.app.schemas import Rate

API = "http://localhost:8010"
TRADE_DAY = "2024-01-03"
BUY = {
    "date": TRADE_DAY, "type": "buy", "ticker": "EXM", "exchange": "XAMS",
    "name": "Example Equity", "currency": "EUR", "quantity": "1.25", "price": "9.99",
    "fee": "0.01",
}
SELL = {**BUY, "type": "sell", "quantity": "0.30", "price": "10.10"}
DEPOSIT = {"date": TRADE_DAY, "type": "deposit", "amount": "500.01"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "ledger.sqlite3"), base_url=API) as session:
        yield session


def portfolio(client, workspace="real"):
    response = client.get("/api/portfolio", params={"workspace": workspace})
    assert response.status_code == 200, response.text
    return response.json()


def test_default_is_empty_and_demo_is_isolated(client):
    real = portfolio(client)
    assert real["workspace"] == "real"
    assert real["transactions"] == []
    assert real["summary"]["value"] is None or Decimal(real["summary"]["value"]) == 0
    assert real["settings"]["base_currency"] == "EUR"
    assert real["settings"]["theme"] == "light"

    demo = portfolio(client, "demo")
    assert len(demo["holdings"]) == 6
    assert isinstance(demo["summary"]["value"], str)
    assert Decimal(90_000) < Decimal(demo["summary"]["value"]) < Decimal(155_000)
    assert len(demo["history"]) > 250
    assert len(demo["dividends"]["entries"]) > 2
    assert {price["source"] for price in demo["prices"]} == {"demo"}
    assert demo["settings"]["theme"] == "light"
    response = client.post("/api/transactions?workspace=demo", json=DEPOSIT)
    assert response.status_code == 201
    assert portfolio(client)["transactions"] == []


def test_market_refresh_updates_holdings_and_preserves_manual_inputs(tmp_path, monkeypatch):
    from backend.app import market

    monkeypatch.setattr(market, "BENCHMARKS", ())  # benchmark quotes are covered by their own test

    today = date.today()
    day = today.isoformat()
    fake_key = "test-provider-key"
    calls = []

    class FixtureProvider(providers.TwelveDataProvider):
        class FixtureOpener:
            def open(self, request, timeout):
                url = urlsplit(request.full_url)
                query = parse_qs(url.query)
                calls.append((url.path, query))
                assert url.netloc == "api.twelvedata.com"
                assert query["apikey"] == [fake_key]
                assert timeout == 8
                if url.path == "/quote":
                    assert query["symbol"] == ["EXM"]
                    # Twelve Data files Nasdaq stocks under a market tier such as XNGS.
                    assert query["exchange"] == ["NASDAQ"] and "mic_code" not in query
                    payload = {
                        "symbol": "EXM", "mic_code": "XNGS", "datetime": day,
                        "currency": "USD", "close": "110",
                    }
                else:
                    assert url.path == "/exchange_rate" and query["symbol"] == ["USD/EUR"]
                    payload = {"symbol": "USD/EUR", "rate": "0.85", "timestamp": int(datetime.now(UTC).timestamp())}
                return BytesIO(json.dumps(payload).encode())

        opener = FixtureOpener()

    db_path = tmp_path / "market.sqlite3"
    with TestClient(create_app(db_path, quote_provider=FixtureProvider()), base_url=API) as session:
        assert session.post("/api/market-data/refresh").status_code == 409
        assert session.post("/api/market-data/refresh?workspace=demo").status_code == 409
        assert session.put("/api/market-data/connection?workspace=demo", json={"api_key": fake_key}).status_code == 409
        assert session.put("/api/market-data/connection", json={"api_key": "invalid key"}).status_code == 422
        connect = session.put("/api/market-data/connection", json={"api_key": fake_key})
        assert connect.status_code == 200 and connect.json()["connected"]
        assert fake_key not in connect.text
        assert not calls

        past = (today - timedelta(days=1)).isoformat()
        buy = {
            **BUY, "date": past, "currency": "USD", "quantity": "1", "price": "100",
            "fee": "0", "exchange": "NASDAQ", "fx_rate": "1",
        }
        assert session.post("/api/transactions", json=buy).is_success
        refresh = session.post("/api/market-data/refresh")
        assert refresh.status_code == 200, refresh.text
        assert refresh.json()["prices"] == refresh.json()["rates"] == 1
        assert refresh.json()["issues"] == []
        assert len(calls) == 2
        cached = session.post("/api/market-data/refresh")
        assert cached.json()["cached"] and len(calls) == 2
        assert 0 < cached.json()["retry_after_s"] <= market.MIN_REFRESH_INTERVAL

        data = portfolio(session)
        holding = data["holdings"][0]
        assert holding["price_source"] == holding["current_fx_source"] == "twelvedata"
        assert Decimal(holding["unrealized_pnl_before_fx"]) == Decimal(10)
        assert Decimal(holding["unrealized"]) == Decimal("-6.5")
        assert data["market_data"]["prices"] == 1
        assert data["transactions"][0]["fx_rate"] == "1"
        backup = session.get("/api/backup")
        assert fake_key not in backup.text
        assert backup.json()["prices"][0]["source"] == "twelvedata"
        assert backup.json()["rates"][0]["source"] == "twelvedata"

        assert session.put("/api/prices", json={
            "ticker": "EXM", "exchange": "NASDAQ", "date": day, "currency": "USD", "price": "125",
        }).is_success
        assert session.put("/api/rates", json={"date": day, "currency": "USD", "rate": "0.8"}).is_success
        monkeypatch.setattr(market, "MIN_REFRESH_INTERVAL", 0)
        idle = session.post("/api/market-data/refresh").json()
        assert idle["attempted"] == 0 and len(calls) == 2 and idle["credits_used"] == 2
        monkeypatch.setattr(market.Planner, "due", lambda self, targets, now: list(targets))
        refresh = session.post("/api/market-data/refresh").json()
        assert refresh["prices"] == 0 and refresh["rates"] == 1
        holding = portfolio(session)["holdings"][0]
        assert holding["price_source"] == holding["current_fx_source"] == "manual"
        assert Decimal(holding["price"]) == Decimal(125)
        assert Decimal(holding["unrealized"]) == Decimal(0)

    with TestClient(create_app(db_path, quote_provider=FixtureProvider()), base_url=API) as session:
        assert portfolio(session)["market_data"]["connected"]
        assert session.delete("/api/market-data/connection").json()["connected"] is False
        assert session.post("/api/market-data/refresh").status_code == 409
        assert Decimal(portfolio(session)["holdings"][0]["price"]) == Decimal(125)


def test_provider_rejects_mismatched_listings_and_keeps_api_keys_private(monkeypatch):
    provider = providers.TwelveDataProvider()
    key = "test-private-key"

    def wrong_listing(*args, **kwargs):
        return {
            "symbol": "EXM", "mic_code": "XNYS", "currency": "USD",
            "datetime": date.today().isoformat(), "close": "100",
        }

    with monkeypatch.context() as patch:
        patch.setattr(provider, "_request", wrong_listing)
        with pytest.raises(providers.QuoteUnavailable, match="different listing"):
            provider.quote(key, "EXM", "XNAS", "USD")

    class FixtureOpener:
        def open(self, request, timeout):
            payload = {"status": "error", "code": 401, "message": f"Rejected API key {key}"}
            return BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(provider, "opener", FixtureOpener())
    with pytest.raises(providers.QuoteUnavailable, match="rejected the API key") as result:
        provider.rate(key, "USD")
    assert key not in str(result.value)
    assert result.value.stop


def test_price_refresh_continues_when_fx_response_is_unreadable(tmp_path, monkeypatch):
    from backend.app import market

    monkeypatch.setattr(market, "BENCHMARKS", ())
    class FixtureProvider(providers.TwelveDataProvider):
        class FixtureOpener:
            def open(self, request, timeout):
                if urlsplit(request.full_url).path == "/exchange_rate":
                    return BytesIO(b"Temporarily unavailable")
                return BytesIO(json.dumps({
                    "symbol": "EXM", "mic_code": "XAMS", "datetime": date.today().isoformat(),
                    "currency": "USD", "close": "112",
                }).encode())

        opener = FixtureOpener()

    with TestClient(create_app(tmp_path / "market.sqlite3", quote_provider=FixtureProvider()), base_url=API) as session:
        assert session.post("/api/transactions", json={**BUY, "currency": "USD", "fx_rate": "0.9"}).is_success
        assert session.put("/api/market-data/connection", json={"api_key": "test-key"}).is_success
        result = session.post("/api/market-data/refresh").json()
        assert (result["prices"], result["rates"]) == (1, 0)
        assert result["issues"] == ["USD/EUR: Twelve Data returned an unreadable response for this request."]
        assert Decimal(portfolio(session)["holdings"][0]["price"]) == 112


def test_streamed_quotes_update_the_portfolio_and_keep_newer_prices(tmp_path, monkeypatch):
    from backend.app import market

    monkeypatch.setattr(market, "BENCHMARKS", ())
    timestamp = int(datetime.now(UTC).timestamp())
    stream_events = [
        {"event": "subscribe-status", "status": "ok"},
        {"event": "price", "symbol": "EXM", "exchange": "NYSE", "currency": "USD",
         "price": "800", "timestamp": timestamp},
        {"event": "price", "symbol": "EXM", "exchange": "NASDAQ", "currency": "USD",
         "price": "110", "timestamp": timestamp},
        {"event": "price", "symbol": "EXM", "exchange": "NASDAQ", "currency": "USD",
         "price": "80", "timestamp": timestamp - 1},
        {"event": "price", "symbol": "USD/EUR", "price": "0.85", "timestamp": timestamp},
    ]
    messages = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            pass

        async def send(self, raw):
            messages.append(json.loads(raw))

        async def recv(self):
            if stream_events:
                return json.dumps(stream_events.pop(0))
            await asyncio.sleep(10)

    def connect(url, **options):
        assert url == "wss://ws.twelvedata.com/v1/quotes/price?apikey=test-key"
        return Socket()

    class PollingProvider(providers.TwelveDataProvider):
        def _request(self, path, key, **params):
            if path == "quote":
                return {"symbol": "EXM", "mic_code": "XNAS", "datetime": date.today().isoformat(),
                        "currency": "USD", "close": "80"}
            return {"symbol": "USD/EUR", "timestamp": timestamp - 5, "rate": "0.80"}

    monkeypatch.setattr(stream, "connect", connect)
    monkeypatch.setattr(stream, "CONFIG_INTERVAL", 0.1)
    monkeypatch.setattr(stream, "WRITE_INTERVAL", 0)
    with TestClient(create_app(tmp_path / "market.sqlite3", quote_provider=PollingProvider()), base_url=API) as session:
        assert session.put("/api/market-data/stream", json={"enabled": True}).status_code == 409
        assert session.put("/api/market-data/stream?workspace=demo", json={"enabled": True}).status_code == 409
        assert session.post("/api/transactions", json={
            **BUY, "exchange": "XNAS", "currency": "USD", "quantity": "1", "price": "100", "fee": "0", "fx_rate": "1",
        }).is_success
        assert session.put("/api/market-data/connection", json={"api_key": "test-key"}).is_success
        assert session.put("/api/market-data/stream", json={"enabled": True}).is_success
        deadline = monotonic() + 5
        while monotonic() < deadline:
            status = session.get("/api/market-data/stream").json()
            if status["state"] == "live" and status["version"] >= 2:
                break
            sleep(0.05)
        else:
            pytest.fail("The stream did not save both observations")
        assert messages[0] == {"action": "subscribe", "params": {"symbols": "EXM:NASDAQ,USD/EUR"}}
        assert status["last_tick"] == timestamp
        assert "test-key" not in str(status)
        assert session.post("/api/market-data/refresh").is_success
        holding = portfolio(session)["holdings"][0]
        assert Decimal(holding["price"]) == 110
        assert Decimal(holding["unrealized"]) == Decimal("-6.5")
        assert session.put("/api/market-data/stream", json={"enabled": False}).json()["state"] == "off"


def test_same_day_order_and_undo_redo_survive_restart(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    with TestClient(create_app(path), base_url=API) as session:
        created = session.post("/api/transactions", json=BUY)
        assert created.status_code == 201, created.text
        assert created.json()["quantity"] == "1.25"
        assert Decimal(created.json()["total_value"]) == -Decimal("12.4975")
        buy_id = created.json()["id"]

        created = session.post("/api/transactions", json=SELL)
        assert created.status_code == 201, created.text
        sell_id = created.json()["id"]
        assert session.post("/api/transactions", json={**SELL, "quantity": "1"}).status_code == 409
        assert session.delete(f"/api/transactions/{buy_id}").status_code == 409
        assert session.put(f"/api/transactions/{sell_id}", json={**SELL, "price": "12.43"}).is_success
        assert session.post("/api/transactions/undo").is_success

    with TestClient(create_app(path), base_url=API) as session:
        before = portfolio(session)
        assert [row["id"] for row in before["transactions"]] == [buy_id, sell_id]
        assert before["transactions"][-1]["price"] == "10.10"
        assert before["can_undo"] and before["can_redo"]
        assert session.post("/api/transactions/redo").is_success
        assert portfolio(session)["transactions"][-1]["price"] == "12.43"
        assert session.post("/api/transactions/undo").is_success
        assert session.post("/api/transactions", json=DEPOSIT).is_success
        assert session.post("/api/transactions/redo").status_code == 409
        assert not portfolio(session)["can_redo"]


def test_market_overrides_do_not_reprice_executed_trades(client):
    today = date.today()
    trade_day = (today - timedelta(days=1)).isoformat()
    currency = "USD"
    fx = {"date": trade_day, "currency": currency, "rate": "0.909090909090909090"}
    assert client.put("/api/rates", json=fx).is_success
    buy = {**BUY, "date": trade_day, "currency": currency, "quantity": "10",
           "price": "100", "fee": "0"}
    created = client.post("/api/transactions", json=buy)
    assert created.status_code == 201, created.text
    assert created.json()["fx_rate"] == fx["rate"]
    assert created.json()["fx_source"] == "manual"
    assert created.json()["fx_date"] == trade_day
    assert client.put("/api/rates", json={**fx, "rate": "0.7"}).is_success
    assert client.put(
        f"/api/transactions/{created.json()['id']}", json={**buy, "notes": "edited"},
    ).json()["fx_rate"] == fx["rate"]
    assert client.put("/api/rates", json={
        **fx, "date": today.isoformat(), "rate": "0.833333333333333333",
    }).is_success
    assert client.put("/api/prices", json={
        "ticker": "EXM", "exchange": "XAMS", "date": today.isoformat(),
        "currency": currency, "price": "120",
    }).is_success

    holding = portfolio(client)["holdings"][0]
    assert isinstance(holding["cost_basis"], str)
    assert Decimal(holding["cost_basis"]).quantize(Decimal("0.01")) == Decimal("909.09")
    assert Decimal(holding["value"]).quantize(Decimal("0.01")) == Decimal("1000.00")
    assert Decimal(holding["unrealized"]).quantize(Decimal("0.01")) == Decimal("90.91")


def test_eur_usd_pair_entry_values_trade_and_preserves_saved_rate(client):
    trade = {**BUY, "currency": "USD", "quantity": "1", "price": "112", "fee": "0"}
    created = client.post("/api/transactions", json={**trade, "fx_units_per_eur": "1.12"})
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["fx_rate"] == "0.8928571428571428571429"
    assert row["fx_source"] == "execution"
    assert row["fx_date"] == TRADE_DAY
    assert "fx_units_per_eur" not in row
    assert Decimal(portfolio(client)["holdings"][0]["cost_basis"]).quantize(Decimal("0.01")) == 100

    path = f"/api/transactions/{row['id']}"
    edited = client.put(path, json={**trade, "notes": "Kept the original quote"})
    assert edited.json()["fx_rate"] == row["fx_rate"]
    corrected = client.put(path, json={**trade, "fx_units_per_eur": "1.25"})
    assert corrected.json()["fx_rate"] == "0.8"
    assert Decimal(portfolio(client)["holdings"][0]["cost_basis"]).quantize(Decimal("0.01")) == Decimal("89.60")
    assert client.put(path, json={**trade, "fx_units_per_eur": "0"}).status_code == 422
    assert client.put(path, json={**trade, "fx_rate": "0.8", "fx_units_per_eur": "1.25"}).status_code == 422
    assert client.put(path, json={**trade, "currency": "EUR", "fx_units_per_eur": "1.25"}).status_code == 422
    assert "fx_units_per_eur" not in client.get("/api/backup").json()["transactions"][0]


def test_gbx_alias_and_weekend_capture_use_original_pence_units(client):
    observed_day = "2024-01-05"
    trade = {
        **BUY, "date": "2024-01-07", "currency": "GBp", "price": "1200.50",
        "quantity": "10", "fee": "0",
    }
    assert client.put("/api/rates", json={
        "date": observed_day, "currency": "gbp", "rate": "1.25000000000000000001",
    }).is_success
    assert client.put("/api/rates", json={
        "date": observed_day, "currency": "GBX", "rate": "0.0125",
    }).status_code == 422
    assert client.put("/api/settings", json={"base_currency": "GBp"}).status_code == 422

    created = client.post("/api/transactions", json=trade)
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["currency"] == "GBX"
    assert record["price"] == "1200.50"
    assert record["total_value"] == "-12005.00"
    assert record["fx_rate"] == "0.0125000000000000000001"
    assert (record["fx_date"], record["fx_source"]) == (observed_day, "manual")
    purchase_in_pounds = client.post(
        "/api/transactions", json=trade | {"currency": "GBP", "price": "12.005"},
    ).json()
    assert purchase_in_pounds["currency"] == "GBP"
    assert purchase_in_pounds["fx_rate"] == "1.25000000000000000001"

    imported = client.post("/api/prices/import", json={
        "csv": "ticker,exchange,date,currency,price\nEXM,XAMS,2024-01-08,GBp,1250.10\n",
    })
    assert imported.json() == {"count": 1}
    backup = client.get("/api/backup").json()
    assert backup["prices"][0]["currency"] == "GBX"
    assert backup["prices"][0]["price"] == "1250.10"
    assert client.post("/api/restore", json=backup).is_success


def test_only_dated_fx_is_captured_and_explicit_correction_is_undoable(client):
    trade = {**BUY, "date": "2024-01-12", "currency": "USD"}
    for observation in ("2024-01-04", "2024-01-13"):
        assert client.put("/api/rates", json={
            "date": observation, "currency": "USD", "rate": "0.9",
        }).is_success
    added = client.post("/api/transactions", json=trade).json()
    tx_path = f"/api/transactions/{added['id']}"
    assert added["fx_rate"] is None
    assert added["fx_date"] is None
    assert added["fx_source"] is None
    assert client.put("/api/rates", json={
        "date": "2024-01-09", "currency": "USD", "rate": "0.91",
    }).is_success
    edited = client.put(tx_path, json=trade | {"notes": "Late reference remains provisional"})
    assert edited.json()["fx_rate"] is None
    manual = client.put(tx_path, json=trade | {"fx_rate": "0.91"})
    assert manual.json()["fx_rate"] == "0.91"
    assert (manual.json()["fx_date"], manual.json()["fx_source"]) == (trade["date"], "execution")
    assert client.post("/api/transactions/undo").is_success
    assert client.get("/api/backup").json()["transactions"][0]["fx_rate"] is None
    assert client.post("/api/transactions/redo").is_success
    stored = client.get("/api/backup").json()["transactions"][0]
    assert (stored["fx_rate"], stored["fx_source"]) == ("0.91", "execution")


def test_existing_sqlite_record_loads_without_rewriting_original_fx(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    trade = BUY | {"currency": "USD", "fx_rate": "0.901000"}
    with TestClient(create_app(path), base_url=API) as session:
        assert session.post("/api/transactions", json=trade).is_success
        before = session.get("/api/backup").json()
    legacy = before["transactions"][0]
    legacy.pop("fx_date")
    legacy.pop("fx_source")
    original_json = json.dumps(legacy)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE ledger SET payload = ? WHERE id = ?", (original_json, legacy["id"]))

    with TestClient(create_app(path), base_url=API) as session:
        restored = portfolio(session)["transactions"][0]
        assert restored["fx_rate"] == "0.901000"
        assert restored["fx_date"] is None and restored["fx_source"] is None
        assert session.get("/api/backup").json()["transactions"] == [legacy]
        assert session.post("/api/restore", json=before).is_success


def test_reimporting_export_preserves_equally_priced_lots_and_fx_provenance(client):
    trade = BUY | {"currency": "USD", "fx_rate": "0.900"}
    for source in (trade, trade, trade | {"fx_rate": "0.905"}):
        assert client.post("/api/transactions", json=source).is_success
    csv = client.get("/api/transactions/csv").text
    supplied_mapping = {
        field: field for field in ("date", "type", "ticker", "quantity", "price", "currency", "fx_rate")
    }

    # Exporting and restoring duplicate acquisitions must preserve their count,
    # including two equal fills and a third fill with a distinct execution FX.
    for _ in range(3):
        assert client.post("/api/transactions/undo").is_success
    preview = client.post("/api/transactions/import/preview", json={
        "csv": csv, "mapping": supplied_mapping,
    }).json()
    assert preview["valid_count"] == 3
    assert all(row["transaction"]["fx_source"] == "execution" for row in preview["rows"])
    imported = client.post("/api/transactions/import", json={"csv": csv}).json()
    assert imported["valid_count"] == 3
    rows = client.get("/api/backup").json()["transactions"]
    assert [row["fx_rate"] for row in rows] == ["0.900", "0.900", "0.905"]
    repeated = client.post("/api/transactions/import/preview", json={"csv": csv}).json()
    assert repeated["valid_count"] == 0
    assert all(row["duplicate"] for row in repeated["rows"])


def test_csv_preview_mapping_duplicate_detection_and_batch_undo(client):
    assert client.post("/api/transactions", json=DEPOSIT).is_success
    csv = (
        "Action,Date,Symbol,Units,Gross,Unit price\n"
        "sell,2024-01-05,EXM,0.50,,12\n"
        "buy,2024-01-04,EXM,0.75,,10\n"
        "sell,2024-01-05,EXM,10,,12\n"
        "deposit,2024-01-03,,,500.0100,\n"
        "buy,invalid,EXM,0.25,,12\n"
    )
    mapping = {
        "type": "Action", "date": "Date", "ticker": "Symbol",
        "quantity": "Units", "amount": "Gross", "price": "Unit price",
    }
    preview = client.post("/api/transactions/import/preview", json={"csv": csv, "mapping": mapping})
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["valid_count"] == 2
    assert result["rows"][2]["errors"]
    assert result["rows"][3]["duplicate"]
    assert result["rows"][4]["errors"]
    assert len(portfolio(client)["transactions"]) == 1

    uploaded = client.post("/api/transactions/import", json={"csv": csv, "mapping": mapping})
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["valid_count"] == 2
    assert len(portfolio(client)["transactions"]) == 3
    assert client.post("/api/transactions/undo").is_success
    assert len(portfolio(client)["transactions"]) == 1


def test_csv_export_escapes_spreadsheet_formulas_and_round_trips(client):
    source = {**DEPOSIT, "name": "'Cash", "notes": "=1+1"}
    assert client.post("/api/transactions", json=source).is_success
    csv = client.get("/api/transactions/csv").text
    assert "'=1+1" in csv and "''Cash" in csv
    assert client.post("/api/transactions/undo").is_success
    preview = client.post("/api/transactions/import/preview", json={"csv": csv}).json()
    assert preview["valid_count"] == 1
    assert preview["rows"][0]["transaction"]["notes"] == "=1+1"
    assert preview["rows"][0]["transaction"]["name"] == "'Cash"


def test_bulk_prices_are_validated_before_any_price_is_written(client):
    csv = "ticker,exchange,date,currency,price\nEXM,XAMS,2024-05-01,EUR,19.90\n"
    invalid = client.post("/api/prices/import", json={"csv": csv + "ABC,,2024-06-01,EUR,-4"})
    assert invalid.status_code == 422
    assert portfolio(client)["prices"] == []
    response = client.post("/api/prices/import", json={"csv": csv})
    assert response.json() == {"count": 1}
    assert portfolio(client)["prices"][0]["price"] == "19.90"


def test_backup_validation_is_atomic_and_scope_is_preserved(client):
    created = client.post("/api/transactions", json=DEPOSIT).json()
    backup = client.get("/api/backup").json()
    assert backup["version"] == 1 and backup["workspace"] == "real"
    assert "total_value" not in backup["transactions"][0]
    duplicate_ids = backup | {"transactions": backup["transactions"] * 2}
    assert client.post("/api/restore", json=duplicate_ids).status_code == 422
    assert [row["id"] for row in portfolio(client)["transactions"]] == [created["id"]]
    demo_backup = client.get("/api/backup?workspace=demo").json()
    assert client.post("/api/restore", json=demo_backup).status_code == 422
    assert client.post("/api/restore", json=demo_backup | {"workspace": "real"}).status_code == 422
    assert client.post("/api/transactions/undo").is_success
    assert client.post("/api/restore", json=backup).is_success
    result = portfolio(client)
    assert [row["id"] for row in result["transactions"]] == [created["id"]]
    assert not result["can_undo"] and not result["can_redo"]


def test_host_and_origin_checks(client):
    assert client.get("/api/health", headers={"Host": "invalid.example"}).status_code == 400
    blocked = client.post("/api/transactions", json=DEPOSIT, headers={
        "Origin": "https://invalid.example", "Sec-Fetch-Site": "cross-site",
    })
    assert blocked.status_code == 403
    assert blocked.headers["cache-control"] == "no-store"
    assert client.post("/api/transactions/undo", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/transactions", json=DEPOSIT, headers={
        "Origin": "http://localhost:5173",
    }).status_code == 201
    assert client.post("/api/transactions", json={**DEPOSIT, "date": "1000-01-01"}).status_code == 422


def test_rate_provider_is_cached_and_degrades_without_replacing_manual_rates(tmp_path):
    class StubECB:
        def __init__(self):
            self.calls = []

        def fetch(self, start, end):
            self.calls.append((start, end))
            return [Rate(currency="USD", date=end, rate=Decimal("0.75"), source="ecb")]

    stub = StubECB()
    path = tmp_path / "ledger.sqlite3"
    start, end = "2024-01-03", "2024-01-10"
    with TestClient(create_app(path, stub), base_url=API) as session:
        assert session.put("/api/rates", json={
            "date": end, "currency": "USD", "rate": "0.9",
        }).is_success
        result = session.post("/api/rates/refresh", json={"start": start, "end": end})
        assert result.json() == {"count": 1, "cached": False}

    with TestClient(create_app(path, stub), base_url=API) as session:
        result = session.post("/api/rates/refresh", json={"start": start, "end": end})
        assert result.json() == {"count": 0, "cached": True}
        assert len(stub.calls) == 1
        assert len(portfolio(session)["rates"]) == 2
        purchase = session.post("/api/transactions", json={
            **BUY, "date": end, "currency": "USD",
        })
        assert purchase.json()["fx_rate"] == "0.9"
        assert session.post("/api/rates/refresh?workspace=demo").status_code == 409

    class OfflineECB:
        def fetch(self, start, end):
            raise providers.ProviderUnavailable("Temporarily offline.")

    with TestClient(create_app(path, OfflineECB()), base_url=API) as session:
        assert session.post("/api/rates/refresh", json={
            "start": "2024-02-01", "end": "2024-03-01",
        }).status_code == 503
        assert len(portfolio(session)["rates"]) == 2
        assert session.post("/api/rates/refresh", json={
            "start": "2024-02-01", "end": "2024-03-01",
        }).status_code == 429


def test_ecb_parser_inverts_reference_direction(monkeypatch):
    def open_csv(request, timeout):
        assert request.full_url.startswith("https://data-api.ecb.europa.eu/")
        assert timeout > 0
        return BytesIO(
            b"CURRENCY,TIME_PERIOD,OBS_VALUE\nUSD,2024-01-03,1.25\nJPY,2024-01-03,160\n"
        )

    monkeypatch.setattr(providers, "urlopen", open_csv)
    result = providers.ECBProvider().fetch(date(2024, 1, 3), date(2024, 1, 3))
    assert [(item.currency, item.rate) for item in result] == [
        ("USD", Decimal("0.8")), ("JPY", Decimal("0.00625")),
    ]


def test_default_ecb_range_covers_dated_eur_funding_after_base_change(tmp_path):
    class StubECB:
        def __init__(self):
            self.bounds = None

        def fetch(self, start, end):
            self.bounds = (start, end)
            return []

    stub = StubECB()
    with TestClient(create_app(tmp_path / "ledger.sqlite3", stub), base_url=API) as session:
        assert session.put("/api/settings", json={"base_currency": "CHF"}).is_success
        assert session.post("/api/transactions", json=DEPOSIT | {"date": "2012-01-03"}).is_success
        assert session.post("/api/rates/refresh").is_success
        assert stub.bounds == (date(2011, 12, 1), date.today())


def test_incremental_rate_fetch_revalidates_recent_days_and_preserves_old_coverage():
    first, end = date(2020, 1, 1), date(2024, 5, 10)
    now = datetime(2024, 5, 10, 12, tzinfo=UTC)
    coverage = rate_coverage(None, first, end, now)
    assert pending_rate_range(coverage, first, end, now + timedelta(hours=2)) is None
    assert pending_rate_range(coverage, first, end, now + timedelta(hours=5)) == (
        date(2024, 5, 8), end,
    )
    prior_start, prior_end = date(2018, 1, 1), date(2018, 2, 1)
    coverage = rate_coverage(coverage, prior_start, prior_end, now + timedelta(hours=1))
    assert pending_rate_range(coverage, first, end, now + timedelta(hours=2)) is None
    assert pending_rate_range(coverage, prior_start, prior_end, now) is None


def test_nasdaq_market_tiers_are_the_same_venue(monkeypatch):
    provider = providers.TwelveDataProvider()
    sent = {}

    def nasdaq_quote(path, key, **params):
        sent.update(params)
        return {"symbol": "NVDA", "mic_code": "XNGS", "currency": "USD",
                "datetime": date.today().isoformat(), "close": "180.5"}

    monkeypatch.setattr(provider, "_request", nasdaq_quote)
    for exchange in ("XNAS", "XNGS", "NASDAQ"):
        quote = provider.quote("key", "NVDA", exchange, "USD")
        assert quote.price == Decimal("180.5") and quote.exchange == exchange
        assert sent["exchange"] == "NASDAQ" and "mic_code" not in sent
    with pytest.raises(providers.QuoteUnavailable, match="different listing"):
        provider.quote("key", "NVDA", "XNYS", "USD")

    target = ("NVDA", "XNGS", "USD")
    assert stream._topic(target) == "NVDA:NASDAQ"
    tick = {"event": "price", "symbol": "NVDA", "mic_code": "XNGS", "currency": "USD",
            "price": Decimal(181), "timestamp": int(datetime.now().timestamp())}
    for exchange in ("XNAS", "XNGS"):
        assert stream._observation(tick, ("NVDA", exchange, "USD")).price == Decimal(181)


def test_stock_search_returns_trackable_listings(tmp_path):
    searches = []

    class FixtureProvider(providers.TwelveDataProvider):
        class FixtureOpener:
            def open(self, request, timeout):
                url = urlsplit(request.full_url)
                query = parse_qs(url.query)
                assert url.path == "/symbol_search"
                searches.append(query["symbol"][0])
                return BytesIO(json.dumps({"status": "ok", "data": [
                    {"symbol": "NVDA", "instrument_name": "NVIDIA Corp", "exchange": "NASDAQ",
                     "mic_code": "XNGS", "instrument_type": "Common Stock", "country": "United States",
                     "currency": "USD"},
                    {"symbol": "NVDA", "instrument_name": "NVIDIA Corp", "exchange": "NASDAQ",
                     "mic_code": "XNGS", "currency": "USD"},
                    {"symbol": "NVD", "instrument_name": "NVIDIA Corp", "exchange": "XETR",
                     "mic_code": "XETR", "currency": "EUR"},
                    {"symbol": "0R1I", "instrument_name": "NVIDIA Corp", "exchange": "LSE",
                     "mic_code": "XLON", "currency": "GBp"},
                    {"symbol": "NVDA", "instrument_name": "NVIDIA Corp", "exchange": "BVL",
                     "mic_code": "XLIM", "currency": "PEN"},
                    {"symbol": "bad ticker", "mic_code": "XNAS", "currency": "USD"},
                    "not a listing",
                ]}).encode())

        opener = FixtureOpener()

    with TestClient(create_app(tmp_path / "search.sqlite3", quote_provider=FixtureProvider()), base_url=API) as session:
        assert session.get("/api/market-data/search", params={"q": "nvidia"}).status_code == 409
        assert session.get("/api/market-data/search", params={"q": "nvidia", "workspace": "demo"}).status_code == 409
        assert session.put("/api/market-data/connection", json={"api_key": "test-key"}).is_success
        assert session.get("/api/market-data/search", params={"q": ""}).status_code == 422
        result = session.get("/api/market-data/search", params={"q": "  nvidia "})
        assert result.status_code == 200, result.text
        assert [(row["ticker"], row["exchange"], row["currency"]) for row in result.json()] == [
            ("NVDA", "XNGS", "USD"), ("NVD", "XETR", "EUR"), ("0R1I", "XLON", "GBX"),
        ]
        assert result.json()[0] == {
            "ticker": "NVDA", "exchange": "XNGS", "currency": "USD", "name": "NVIDIA Corp",
            "venue": "NASDAQ", "asset_type": "Common Stock", "country": "United States",
        }
        assert session.get("/api/market-data/search", params={"q": "NVIDIA"}).json() == result.json()
        assert searches == ["nvidia"]


def test_purchases_paid_with_new_money_keep_cash_and_count_as_contributions(client):
    paid = BUY | {"quantity": "10", "price": "100", "fee": "1", "external_cash": True}
    assert client.post("/api/transactions", json=paid).is_success
    assert client.put("/api/prices", json={
        "ticker": "EXM", "exchange": "XAMS", "date": TRADE_DAY, "currency": "EUR", "price": "120",
    }).is_success
    data = portfolio(client)
    summary = data["summary"]
    holding = data["holdings"][0]
    assert Decimal(summary["cash"]) == 0
    assert Decimal(summary["net_contributions"]) == Decimal(1001)
    assert Decimal(summary["value"]) == Decimal(holding["value"])
    assert data["transactions"][0]["total_value"] == "0"
    assert data["contributions"] == [{"month": TRADE_DAY[:7], "amount": "1001"}]

    # Proceeds withdrawn on sale leave cash untouched and reduce contributions.
    withdrawn = SELL | {"quantity": "4", "price": "110", "fee": "0", "external_cash": True}
    assert client.post("/api/transactions", json=withdrawn).is_success
    summary = portfolio(client)["summary"]
    assert Decimal(summary["cash"]) == 0
    assert Decimal(summary["net_contributions"]) == Decimal(561)

    # The flag only applies to trades.
    deposit = client.post("/api/transactions", json=DEPOSIT | {"external_cash": True}).json()
    assert deposit["external_cash"] is False


def test_fund_purchases_marks_only_buys_that_cash_did_not_cover(client):
    first = BUY | {"quantity": "10", "price": "40", "fee": "0"}
    assert client.post("/api/transactions", json=DEPOSIT | {"amount": "500"}).is_success
    covered = client.post("/api/transactions", json=first).json()
    unfunded = client.post("/api/transactions", json=first | {"quantity": "5"}).json()
    usd = client.post("/api/transactions", json=first | {"currency": "USD", "fx_rate": "0.9"}).json()

    def balances():
        return {row["currency"]: Decimal(row["balance"]) for row in portfolio(client)["summary"]["cash_breakdown"]}

    assert balances() == {"EUR": -100, "USD": -400}

    result = client.post("/api/transactions/fund-purchases").json()
    assert result == {"updated": 2}
    rows = {row["id"]: row for row in portfolio(client)["transactions"]}
    assert rows[covered["id"]]["external_cash"] is False
    assert rows[unfunded["id"]]["external_cash"] is True
    assert rows[usd["id"]]["external_cash"] is True
    assert balances() == {"EUR": 100}
    assert client.post("/api/transactions/fund-purchases").json() == {"updated": 0}

    # One undo restores the original ledger.
    assert client.post("/api/transactions/undo").is_success
    assert balances() == {"EUR": -100, "USD": -400}


def test_new_money_flag_survives_csv_export_and_import(client):
    assert client.post("/api/transactions", json=BUY | {"external_cash": True}).is_success
    csv = client.get("/api/transactions/csv").text
    assert "external_cash" in csv.splitlines()[0]
    assert client.post("/api/transactions/undo").is_success
    assert client.post("/api/transactions/import", json={"csv": csv}).json()["valid_count"] == 1
    assert portfolio(client)["transactions"][0]["external_cash"] is True
    assert client.post("/api/transactions/import/preview", json={"csv": csv}).json()["valid_count"] == 0


def test_unfunded_foreign_buy_hides_currency_loss_until_funded(client):
    # A USD buy paid from USD cash that was never deposited leaves a short USD balance.
    # That short balance gains exactly what the stock loses on the currency, so the
    # attribution shows almost no FX effect while the holding shows the full loss.
    today = date.today().isoformat()
    buy = BUY | {"ticker": "NVDA", "exchange": "XNAS", "currency": "USD", "quantity": "10", "price": "100",
                 "fee": "0", "fx_rate": "0.95"}
    assert client.post("/api/transactions", json=buy).is_success
    assert client.put("/api/prices", json={
        "ticker": "NVDA", "exchange": "XNAS", "date": today, "currency": "USD", "price": "100"}).is_success
    assert client.put("/api/rates", json={"date": today, "currency": "USD", "rate": "0.85"}).is_success

    def figures():
        data = portfolio(client)
        holding = data["holdings"][0]
        return Decimal(holding["unrealized"]), Decimal(data["pnl"]["currency_pnl"])

    holding_after_fx, currency_pnl = figures()
    assert holding_after_fx == Decimal(-100)
    assert currency_pnl == 0

    assert client.post("/api/transactions/fund-purchases").json() == {"updated": 1}
    holding_after_fx, currency_pnl = figures()
    assert holding_after_fx == currency_pnl == Decimal(-100)


def _provider_fixture(calls, dividend_payload):
    """A Twelve Data stand-in that prices EXM, the two benchmark ETFs and USD."""
    today = date.today()

    class FixtureProvider(providers.TwelveDataProvider):
        class FixtureOpener:
            def open(self, request, timeout):
                url = urlsplit(request.full_url)
                query = parse_qs(url.query)
                calls.append((url.path, query.get("symbol", [""])[0]))
                symbol = query.get("symbol", [""])[0]
                if url.path == "/quote":
                    mic = {"EXM": "XAMS"}.get(symbol, "XETR")
                    payload = {"symbol": symbol, "mic_code": mic, "datetime": today.isoformat(),
                               "currency": "EUR", "close": "110"}
                elif url.path == "/time_series":
                    start = date.fromisoformat(query["start_date"][0])
                    values = [{"datetime": (start + timedelta(days=offset)).isoformat(), "close": str(100 + offset)}
                              for offset in range((today - start).days + 1)]
                    payload = {"meta": {"symbol": symbol, "currency": "EUR"}, "values": values, "status": "ok"}
                elif url.path == "/dividends":
                    payload = dividend_payload(symbol)
                else:
                    payload = {"symbol": "USD/EUR", "rate": "0.85", "timestamp": int(datetime.now(UTC).timestamp())}
                return BytesIO(json.dumps(payload).encode())

        opener = FixtureOpener()

    return FixtureProvider()


def test_benchmarks_get_their_history_once_and_feed_the_chart(tmp_path, monkeypatch):
    from backend.app import market

    calls = []
    provider = _provider_fixture(calls, lambda symbol: {})
    with TestClient(create_app(tmp_path / "bench.sqlite3", quote_provider=provider), base_url=API) as session:
        session.put("/api/market-data/connection", json={"api_key": "test-provider-key"})
        start = (date.today() - timedelta(days=20)).isoformat()
        assert session.post("/api/transactions", json={**BUY, "date": start}).is_success
        monkeypatch.setattr(market, "MIN_REFRESH_INTERVAL", 0)
        for _ in range(3):
            assert session.post("/api/market-data/refresh").status_code == 200
        histories = [symbol for path, symbol in calls if path == "/time_series"]
        assert sorted(histories) == ["EUNL", "SXR8"]
        data = portfolio(session)
        assert [index["id"] for index in data["benchmarks"]] == ["msci_world", "sp500"]
        first = next(point for point in data["history"] if point["benchmarks"]["msci_world"])
        assert Decimal(data["history"][-1]["benchmarks"]["msci_world"]) > Decimal(first["benchmarks"]["msci_world"])
        assert data["markets"] and data["markets"][0]["mic"] == "XAMS"


def test_dividend_dates_show_unavailable_without_a_paid_plan(tmp_path):
    calls = []
    provider = _provider_fixture(calls, lambda symbol: {"status": "error", "code": 403, "message": "plan"})
    with TestClient(create_app(tmp_path / "div.sqlite3", quote_provider=provider), base_url=API) as session:
        assert portfolio(session)["dividend_forecast"]["status"] == "disconnected"
        session.put("/api/market-data/connection", json={"api_key": "test-provider-key"})
        assert session.post("/api/transactions", json=BUY).is_success
        assert portfolio(session)["dividend_forecast"]["status"] == "pending"
        result = session.post("/api/dividends/refresh").json()
        assert result["looked_up"] == 1
        forecast = portfolio(session)["dividend_forecast"]
        assert forecast["status"] == "unavailable" and forecast["annual"] is None
        # A plan refusal is retried the next day, not on every page visit.
        assert session.post("/api/dividends/refresh").json()["looked_up"] == 0


def test_dividend_dates_project_announced_and_repeating_payments(tmp_path):
    today = date.today()
    last_year = (today - timedelta(days=200)).isoformat()
    announced = (today + timedelta(days=30)).isoformat()
    payload = {"meta": {"symbol": "EXM", "currency": "EUR"},
               "dividends": [{"ex_date": last_year, "amount": 0.5}, {"ex_date": announced, "amount": 0.6}]}
    provider = _provider_fixture([], lambda symbol: payload)
    with TestClient(create_app(tmp_path / "div2.sqlite3", quote_provider=provider), base_url=API) as session:
        session.put("/api/market-data/connection", json={"api_key": "test-provider-key"})
        assert session.post("/api/transactions", json={**BUY, "quantity": "10"}).is_success
        assert session.put("/api/prices", json={
            "ticker": "EXM", "exchange": "XAMS", "date": today.isoformat(), "currency": "EUR", "price": "20",
        }).is_success
        session.post("/api/dividends/refresh")
        forecast = portfolio(session)["dividend_forecast"]
        assert forecast["status"] == "available"
        assert [row["estimated"] for row in forecast["upcoming"]] == [False, True]
        assert forecast["next"]["ex_date"] == announced
        assert Decimal(forecast["annual"]) == Decimal("11.0")
        assert Decimal(forecast["yield"]) == Decimal("0.055")


def test_settings_store_icon_colours_and_refresh_preferences(client):
    settings = portfolio(client)["settings"]
    assert settings["auto_refresh"] is True and settings["asset_colors"] == {}
    saved = client.put("/api/settings", json={**settings, "asset_colors": {"EXM@XAMS": "#76b900"},
                                              "auto_refresh": False, "reduce_motion": True})
    assert saved.status_code == 200, saved.text
    settings = portfolio(client)["settings"]
    assert settings["asset_colors"] == {"EXM@XAMS": "#76b900"}
    assert settings["auto_refresh"] is False and settings["reduce_motion"] is True
    bad = client.put("/api/settings", json={**settings, "asset_colors": {"EXM@XAMS": "red"}})
    assert bad.status_code == 422
