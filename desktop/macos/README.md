# EuroPortfolio macOS developer kit

Build EuroPortfolio locally as an app with its own window. The kit contains the React build, the FastAPI backend, and a small native macOS launcher. It contains no portfolio records.

## Install on your Mac

You need macOS 12 or later, Python 3.11 or later, and Apple's Command Line Tools. The installer uses your internet connection once to install Python dependencies. If you need the Apple tools, run `xcode-select --install` and finish the installer it opens.

1. Extract the ZIP and open Terminal.
2. Run `/bin/sh` followed by the path to the extracted `install.sh`. You can type `/bin/sh ` and drag `install.sh` from Finder into Terminal to insert the path. Press Return.
3. Open `EuroPortfolio.app` in your home folder's `Applications` directory. From Terminal, you can also run the command below.

```sh
open "$HOME/Applications/EuroPortfolio.app"
```

The installer builds the app on your Mac and applies a local ad hoc signature. Apple notarization is outside this developer build. Python must stay installed on the Mac because the app's Python environment uses that installation.

## Portfolio data

The app starts FastAPI on loopback and stops the server when its window closes. The SQLite database lives at `~/Library/Application Support/EuroPortfolio/europortfolio.sqlite3`. The developer kit starts with a separate empty portfolio. To carry over an existing portfolio, download a backup from Settings in the original app and restore it from Settings in the desktop app. The fictional demo is available in both apps.

To reinstall, quit EuroPortfolio, move the existing `.app` aside in Finder, and run the installer. Your database stays in Application Support. To use a different Python installation, point `EUROPORTFOLIO_PYTHON` at that Python executable when running the installer.

## Automatic prices and FX

In the personal portfolio, open **Settings → Live market data** and enter a Twelve Data API key. When adding a holding, search for it by name, ticker or ISIN, or enter a ticker and exchange code such as `AAPL` and `XNAS`. While an exchange is open, prices refresh every one to a few minutes within the free plan’s daily credits. Enable **Stream live quotes** if your key supports Twelve Data WebSockets. The app can receive updates while its window is in the background. Periodic refreshes remain available when a stream is unavailable. The key stays in the local database between launches and is excluded from portfolio backups.

## Build the ZIP from source

From the repository root, build the React frontend and run the kit builder. Linux and macOS can assemble the ZIP. Compiling and opening the native app requires a Mac.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python3 desktop/macos/build_kit.py ./dist/EuroPortfolio-macOS-Developer-Kit.zip
```
