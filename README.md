# EuroPortfolio

EuroPortfolio is a local-first, open-source investment portfolio tracker for multi-currency portfolios. It brings transactions from different brokers into one ledger and shows how much of a return came from asset prices and how much came from exchange rates. EUR is the default reporting currency.

A fresh installation opens an empty real portfolio in the light theme. Use the fictional demo to explore the app before entering real financial data. The demo has its own ledger, price history and exchange rates.

![EuroPortfolio dashboard using the fictional demo portfolio](docs/screenshots/dashboard.png)

## Features

- Use **Add stock** on Overview or Holdings to record shares you already own.
- Record buys, sells, dividends, deposits, withdrawals, trading fees and stock splits. Edit, duplicate, sort, filter or search transactions and undo or redo ledger changes.
- Map and validate a broker CSV before import, detect duplicates, and export your ledger as CSV.
- Track positions, cost basis, cash balances, daily change and contributions across EUR, USD, GBP, CHF, JPY, SEK, NOK, CAD and AUD. Enter UK trades and prices in pounds (GBP) or pence (GBX).
- Review gross asset and currency P&L, realized and unrealized gains, and net P&L after fees. The dashboard charts historical price and currency effects and shows how those effects, dividends and fees add up to net portfolio P&L.
- Use **Columns** in Holdings to show acquisition and current FX, local and reporting-currency returns, and P&L. Open a holding or expand its lot count to review purchase-level prices, exchange rates and valuations.
- Review historical valuations, allocation, drawdown, dividends, time-weighted and money-weighted returns, and comparisons with a benchmark for which you supply prices.
- Enter prices and FX rates manually and import prices in bulk. When the real portfolio needs currency conversion, the app checks for ECB rates in the background. You can also refresh rates from Settings. Saved prices and rates are available offline.
- Use **Market charts** to view TradingView stock and FX charts. The chart loads when you select a symbol and ask to view it.
- Switch between light and dark themes, change the reporting currency and display formats, choose FIFO or weighted-average accounting, and back up or restore your portfolio locally.

![EuroPortfolio transaction ledger using the fictional demo portfolio](docs/screenshots/transactions.png)

## Installation and launch

You'll need Python 3.11 or newer, Node.js 22.12 or newer, and npm. Run these commands from the repository root in a POSIX shell.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 3000 --no-access-log
```

Open [EuroPortfolio](http://127.0.0.1:3000). FastAPI serves the built app and API on the same origin. On Windows, use `.venv\Scripts\python.exe` in place of `.venv/bin/python`.

SQLite creates the local database under `data/` by default. Set `EUROPORTFOLIO_DB` before launch to use a different local file. The optional [environment example](.env.example) lists the available overrides. Use Settings to download a backup before moving or replacing your database.

### macOS developer app

The [macOS developer kit](desktop/macos/README.md) builds a native EuroPortfolio window on your Mac. It requires macOS 12 or later, Python 3.11 or later, and Apple Command Line Tools. The kit includes the built frontend. Its installer creates `~/Applications/EuroPortfolio.app` and uses `~/Library/Application Support/EuroPortfolio/` for local data.

To package the developer kit from this repository, build the frontend and run the kit builder.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python3 desktop/macos/build_kit.py /absolute/path/EuroPortfolio-macOS-Developer-Kit.zip
```

### Market data

TradingView charts show the provider’s available quotes. Exchanges can delay quotes. EuroPortfolio calculates valuations from prices entered in Settings or imported from CSV, and from saved ECB or manual exchange rates. Automatic market-price updates need a separate data feed whose terms permit using quotes in the calculations. [TradingView charting examples](https://github.com/tradingview/charting-library-examples)

## Development

Install the development dependencies and launch the API in one terminal.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8010 --reload --no-access-log
```

Launch Vite in another terminal. It proxies API requests to the local FastAPI server.

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open the URL Vite prints. To run the same checks as CI, use these commands.

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check backend tests
npm --prefix frontend run test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

## Architecture

| Path | Role |
| --- | --- |
| [frontend/](frontend/) | React, TypeScript, Vite, Tailwind CSS and Recharts for the responsive interface |
| [backend/](backend/) | FastAPI service, SQLAlchemy persistence, market data adapters and the Decimal accounting engine |
| [tests/](tests/) | Pytest financial engine and API checks |
| [docs/](docs/) | Financial methodology, data formats, and application screenshots |
| [examples/](examples/) | Fictional CSV files for trying the import workflows |
| [.github/workflows/](.github/workflows/) | GitHub Actions for tests, lint, type checking and the production build |

The accounting engine replays the ledger and prices through the valuation date. It preserves original trade amounts and stored execution FX rates and derives reporting-currency cross rates from EUR reference rates. The API sends Decimal results as strings and the browser rounds them for display. Existing SQLite databases, transaction CSVs and backups keep their original EUR-per-unit rate convention. Holdings displays the reciprocal quote in trading units per reporting unit. [Calculation methodology](docs/methodology.md) · [Data formats](docs/data.md)

## Privacy and limitations

- EuroPortfolio runs as a single-user local service without mandatory accounts or telemetry. Keep it bound to loopback. The database, exported transactions and downloaded backups can contain private financial information.
- Equity and ETF prices come from your entries or CSVs. The app can calculate historical performance only on dates with enough price and FX coverage. The 1D range uses daily closes, with no intraday feed.
- The ECB supplies working-day reference rates that can differ from a broker’s execution rates. The app can carry an eligible rate forward for up to seven calendar days and shows when an FX rate was carried forward. Calculations that still need a historical or current rate appear unavailable until the data is supplied.
- Benchmark comparisons use uploaded price data converted to the reporting currency. Benchmark results are labeled as price returns. Use a price series with a consistent treatment of distributions.
- Asset geography and sector use your ledger metadata. ETF look-through and jurisdiction-specific tax reporting are outside the current feature set. Portfolio calculations are for recordkeeping and analysis.

## Roadmap

1. Add broker-specific import profiles and reusable column mappings.
2. Add optional licensed market data providers with explicit provenance and coverage.
3. Add portable backup and migration verification across releases.
4. Expand support for corporate actions and user-supplied total-return benchmarks.

See [Contributing](CONTRIBUTING.md) to run checks, report issues or send a patch. See the [security policy](SECURITY.md) for private vulnerability reporting.

EuroPortfolio is available under the [MIT License](LICENSE).
