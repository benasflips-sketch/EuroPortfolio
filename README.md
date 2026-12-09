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
- Review historical valuations, allocation, drawdown, dividends, time-weighted and money-weighted returns, and comparisons with a benchmark that has saved prices.
- Connect Twelve Data to update stock prices and FX while the app is open. Enter or import prices manually and fetch historical ECB rates from Settings. Saved observations are available offline.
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

Open **Settings → Live market data** in the personal portfolio and enter a Twelve Data API key for your account. EuroPortfolio requests prices for open positions and the configured benchmark, plus EUR exchange rates for relevant currencies. When adding a stock, type a company name, ticker or ISIN in **Find stock or ETF** and pick a listing: EuroPortfolio fills in the ticker, exchange, currency and name it tracks, and you enter the trade details. You can still type the ticker and the exchange’s MIC code yourself, for example `AAPL` and `XNAS`. Nasdaq market tiers (`XNAS`, `XNGS`, `XNMS`, `XNCM`) are treated as one venue. While the app is open, it refreshes prices for listings whose exchange is trading, fetches one closing price after each close, refreshes FX every 15 minutes, and paces requests so 800 daily credits last until midnight UTC. Settings shows the current update interval and credits used. Exchange holidays are detected from stale quotes rather than a calendar.

Enable **Stream live quotes** in **Settings → Live market data** if your key supports Twelve Data WebSockets. The local service stays subscribed while EuroPortfolio is running, including when its window is in the background. The dashboard reads new prices and FX rates every few seconds while visible. Settings shows whether it is receiving quotes, waiting for quotes, or using periodic refresh. Exchanges can be closed or quotes delayed depending on your plan. [Twelve Data API documentation](https://twelvedata.com/docs)

The app also checks about every five minutes. **Refresh quotes** checks on demand, subject to a short cooldown. Larger portfolios rotate through groups of up to eight observations to fit the provider’s per-minute allowance.

The app keeps the latest observation per symbol or currency on each day. Current valuations and **After FX P&L** use those saved observations, with manual entries taking precedence on matching dates. ECB and manual data still supply historical FX, and you can import historical prices from CSV. Use **Market charts** for the separate TradingView display. [TradingView charting examples](https://github.com/tradingview/charting-library-examples)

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
- The local database stores the optional Twelve Data API key separately from portfolio backups. Twelve Data receives the key and requested symbols or pairs for each update.
- Historical performance requires enough saved price and FX observations. Valuation charts use one observation per day. Provider polling updates the latest observation on that date.
- The ECB supplies working-day reference rates that can differ from a broker’s execution rates. The app can carry an eligible rate forward for up to seven calendar days and shows when an FX rate was carried forward. Calculations that still need a historical or current rate appear unavailable until the data is supplied.
- Benchmark comparisons use saved price data converted to the reporting currency. Benchmark results are labeled as price returns. Use a price series with a consistent treatment of distributions.
- Asset geography and sector use your ledger metadata. ETF look-through and jurisdiction-specific tax reporting are outside the current feature set. Portfolio calculations are for recordkeeping and analysis.

## Roadmap

1. Add broker-specific import profiles and reusable column mappings.
2. Expand licensed market data coverage and historical price backfill.
3. Add portable backup and migration verification across releases.
4. Expand support for corporate actions and user-supplied total-return benchmarks.

See [Contributing](CONTRIBUTING.md) to run checks, report issues or send a patch. See the [security policy](SECURITY.md) for private vulnerability reporting.

EuroPortfolio is available under the [MIT License](LICENSE).
