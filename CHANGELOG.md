# Changelog

## Unreleased

- Apple-style interaction pass: buttons and navigation respond on press, segmented controls slide with an interruptible spring, the value chart can be scrubbed to read any date’s value and change, dialogs ease in, and the top bar shows its divider only after scrolling. Calmer number sizes (Classic), neutral summary and Holdings values with ▲/▼ change notes, and support for reduced motion, reduced transparency and increased contrast.
- Explained a currency P&L mismatch: a foreign buy paid from cash never deposited leaves a negative foreign cash balance whose FX gain offsets the holding’s FX loss in attribution. Marking such buys as new money removes the offset.
- Fixed cash going negative when buys were never funded: each buy or sell now says whether it used new money or cash in the portfolio, and a one-click fix marks existing unfunded buys as new money.
- The dashboard summary now shows holdings, cash and total P&L separately; total portfolio value is holdings plus cash. Total P&L (at purchase exchange rates) and After FX P&L are both shown. Cash can be set to your broker’s balance with Adjust, recorded as an undoable deposit or withdrawal.
- Restyled the interface after Apple’s system design: neutral greys, a single blue accent, larger and calmer typography, borderless cards, iOS-style segmented controls and inputs, and a refreshed blue app mark, in both light and dark themes.
- Market prices now refresh on a schedule that follows each exchange’s trading hours: open listings update every one to a few minutes, closed ones get one closing-price fetch, FX updates every 15 minutes, and requests are paced to fit the free plan’s 800 daily credits.
- Added stock search by name, ticker or ISIN when adding a transaction, filling in the listing EuroPortfolio tracks.
- Fixed Nasdaq quotes showing “Price unavailable”: Twelve Data files Nasdaq stocks under market-tier MICs such as XNGS.
- Added a local multi-currency ledger with transaction editing, undo and redo, and CSV import and export.
- Added FIFO and weighted-average accounting, FX decomposition, historical valuation, and portfolio returns.
- Added the dashboard, holdings, analytics, dividends, and settings views.
- Added manual market prices, ECB reference rates, local backup and restore, and a fictional demonstration portfolio.
- Added financial calculation tests, API tests, frontend checks, and GitHub Actions.
- Added lot-level gross asset and currency attribution, fee-inclusive holding P&L, and configurable holdings columns.
- Added dashboard attribution history and a waterfall for price effects, cash and asset FX, dividends, fees and net portfolio P&L.
- Added British pence (GBX) trading units and FX freshness indicators while preserving existing ledgers and backups.
