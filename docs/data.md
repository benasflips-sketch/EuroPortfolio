# Ledger and market data formats

The files in [examples/](../examples/) use fictional assets, prices, brokers and transactions. Use them in a disposable portfolio or save a backup of your work before trying an import.

## Transactions

From Transactions, open the CSV import dialog, choose a file and map its columns to the ledger fields. Inspect the preview for validation errors and duplicates before committing the rows. The [example transaction CSV](../examples/transactions.csv) demonstrates native column names. Use ISO dates such as `2026-03-02`, a period for the decimal separator, and supported currency codes such as USD, GBP or GBX.

- Trades need a ticker or ISIN, quantity, unit price, and transaction currency. Include the ticker and exchange to match dated prices to a specific listing.
- Deposits, withdrawals, fees and dividends use a positive amount in the original currency. Record dividend withholding and fees separately from gross income. Enter a split factor in the quantity column, such as 2 for a two-for-one split.
- In the transaction form, **Execution FX rate** uses units of the trade currency per €1. For example, enter `1.12` for EUR/USD when €1 buys $1.12. A $112 trade then costs €100 before fees. The CSV `fx_rate` column and portfolio backups use **EUR per unit of the trade currency**. With EUR as the reporting currency, Holdings shows the same quote direction as the transaction form. For other reporting currencies it shows trading units per reporting unit.
- For a UK listing, enter the unit used by the source. A quoted price of 250 pence is `250` with `GBX`, or `2.50` with `GBP`. The specific code `GBp` is also accepted as pence. The form’s EUR/GBX rate uses pence per euro. The CSV `fx_rate` for GBX uses euros per penny.
- Exported CSVs include any stored FX observation date and source. Reimporting an export maps those fields automatically. Existing CSV files retain their original rate convention and meaning.

## Manual prices and FX

From Settings, enter a dated closing price or import the [example prices CSV](../examples/prices.csv). Match the ticker and exchange used by your ledger. For a UK listing, enter GBP or GBX as quoted by your price source. Upload the closing prices for each date needed for historical valuation. A benchmark uses its own ticker's uploaded price series.

Enter a dated EUR-per-unit reference rate for any currency you use. For GBX, enter the GBP rate in Settings and the app derives the pence rate. When using the examples, enter the USD rates `0.9090909091` for `2026-03-02` and `0.8333333333` for `2026-03-31` to reproduce the conversion at those two dates.

A refresh requests official ECB reference rates and caches them in SQLite. A manual override takes precedence for the same date and currency. Rates are carried forward by up to seven calendar days when needed. To correct the rate already recorded for a transaction, enter the replacement execution FX in Transactions. Leaving the field blank while editing a transaction whose date and currency are unchanged preserves its saved rate. An unsuccessful refresh leaves available cached and manual rates in place. [ECB Data Portal](https://data.ecb.europa.eu/)

## Backup and restore

Use Settings to download a JSON backup. To restore it, select the backup file in Settings and review the confirmation. Restore a backup to its original real or demo workspace. Restoring replaces that workspace’s transactions, prices, rates and preferences and starts a fresh undo history. Backups and the current SQLite schema keep the same EUR-per-unit convention. New transactions can store the date and source of their saved execution rate. Backups without this optional information still restore. Upgrading keeps existing records and rates in place. Keep backups private and store them outside the repository.
