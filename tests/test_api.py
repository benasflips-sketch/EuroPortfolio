"""API integration tests against an isolated SQLite file."""

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from backend.app import providers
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
