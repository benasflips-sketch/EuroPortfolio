# Ledger and market data formats

The files in [examples/](../examples/) use fictional assets, prices, brokers and transactions. Use them in a disposable portfolio or save a backup of your work before trying an import.

## Transactions

From Transactions, open the CSV import dialog, choose a file and map its columns to the ledger fields. Inspect the preview for validation errors and duplicates before committing the rows. The [example transaction CSV](../examples/transactions.csv) demonstrates native column names. Use ISO dates such as `2026-03-02`, a period for the decimal separator, and three-letter currency codes.

- Trades need a ticker or ISIN, quantity, unit price, and transaction currency. Include the ticker and exchange to match dated prices to a specific listing.
- Deposits, withdrawals, fees and dividends use a positive amount in the original currency. Record dividend withholding and fees separately from gross income. Enter a split factor in the quantity column, such as 2 for a two-for-one split.
- The execution FX rate means **EUR received for one unit of the transaction currency**. If your broker quotes 1.10 USD per EUR, enter the reciprocal, around `0.9090909091`.
- Exported CSVs include the ledger fields and can be mapped back through the same importer.

## Manual prices and FX

From Settings, enter a dated closing price or import the [example prices CSV](../examples/prices.csv). Match the ticker, exchange and listing currency used by your ledger. Upload the closing prices for each date needed for historical valuation. A benchmark uses its own ticker's uploaded price series.

Enter a dated EUR-per-unit reference rate for any currency you use. When using the examples, enter the USD rates `0.9090909091` for `2026-03-02` and `0.8333333333` for `2026-03-31` to reproduce the conversion at those two dates.

A refresh requests official ECB reference rates and caches them in SQLite. An unsuccessful refresh leaves available cached and manual rates in place. [ECB Data Portal](https://data.ecb.europa.eu/)

## Backup and restore

Use Settings to download a JSON backup. To restore it, select the backup file in Settings and review the confirmation. Restore a backup to its original real or demo workspace. Restoring replaces that workspace’s transactions, prices, rates and preferences and starts a fresh undo history. Keep backups private and store them outside the repository.
