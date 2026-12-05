# Financial calculation methodology

EuroPortfolio uses Decimal arithmetic to track the ledger and value it in the chosen reporting currency. Rounding for display does not change stored amounts. These calculations are for portfolio recordkeeping. Cost-basis choices, realized gains and withholding can be treated differently under local tax rules.

## Currency and execution

A stored rate `r(C, t)` gives EUR per unit of currency `C` on date `t`. EUR has a rate of 1. Convert an amount `A` in original currency `C` to reporting currency `B` using this formula.

```text
reporting amount = A × r(C, t) ÷ r(B, t)
```

For executions, the recorded trade rate takes priority for the transaction currency. If that field is blank when a transaction is saved, the ledger stores the applicable cached or manual reference rate when available. Historical conversion can use the latest rate within seven calendar days of the requested date. A transaction saved before a rate was available can use a historical reference rate supplied later. Current values use the latest eligible observation on or before the valuation date. Changing the reporting currency converts each value at its appropriate date. The original amount and any execution rate entered on the transaction remain the same.

## Cost basis and trade gains

A buy adds shares to the position and increases the acquisition basis by gross trade value plus trading fees. A sell reduces the position and records its realized gain.

```text
gross buy or sale = quantity × unit price
acquisition basis = converted gross buy + converted buy fee
net sale proceeds = converted gross sale − converted sale fee
realized gain = net sale proceeds − basis relieved
average acquisition cost = remaining basis ÷ shares held
unrealized gain = current position value − remaining basis
current position value = shares held × closing price × current reporting FX
```

FIFO relieves the oldest eligible lot first, prorating its basis for a partial sale. Weighted-average accounting relieves the same proportion of each open lot, preserving original execution rates for attribution. Transactions on the same date are applied in ledger insertion order. Ledger validation prevents a sale that exceeds the position at that point in the ledger. Shares can be fractional. A split multiplies the number of shares and divides the per-share basis by the split ratio, preserving total basis.

## Asset and FX effects

For each remaining lot, let `L₀` be the original-currency acquisition basis, including fees, and let `L₁` be its current value in original currency. Let `F₀` and `F₁` be the reporting-currency amounts per original currency unit at acquisition and valuation. The price effect holds FX at the acquisition rate. The FX effect uses the current asset value, which assigns the interaction between price and exchange-rate movements to FX.

```text
price effect = (L₁ − L₀) × F₀
FX effect = L₁ × (F₁ − F₀)
unrealized gain = price effect + FX effect
```

Ten shares bought at USD 100 when EUR 1 buys USD 1.10 have a EUR cost of €909.09 before fees. At USD 120 per share and USD 1.20 per EUR, the position is worth €1,000.00. The price increase adds €181.82 at the acquisition rate. The FX change costs €90.91. Together they produce a €90.91 gain, or approximately 10%. For a sale, the same method uses the local proceeds after the sale fee and the sale FX rate. The reporting value of remaining foreign currency cash minus its historical reporting book value is the cash FX effect. The portfolio FX figures include this alongside position FX effects.

## Cash, dividends and portfolio value

The ledger keeps cash by original currency. Deposits and withdrawals are external flows. Buys debit cash, sales credit net proceeds, standalone trading fees debit cash, and confirmed dividends credit cash after withholding and any dividend fee. A split does not affect cash.

```text
net dividend = gross dividend − withheld tax − dividend fee
net contributions = historical converted deposits − historical converted withdrawals
portfolio value = sum of current position values + converted cash balances
total gain = portfolio value − net contributions
simple return = total gain ÷ net contributions
```

Dividend views use converted transaction-date amounts. Confirmed and estimated dividends appear separately. Portfolio value already includes confirmed dividends held as cash and the effect of fees, so the dashboard does not add dividends to total gain a second time. Contribution totals exclude security trades. A holding’s portfolio weight divides its market value by total portfolio value. Asset, sector and geographic allocations use the total of positions with values available. Currency exposure adds positions and cash per currency, then divides the absolute net value by the sum of absolute net currency exposures. Missing or zero denominators can make percentages unavailable.

## Historical values and return measures

For a historical point, replay the transactions through that date, value the remaining shares with eligible closes and convert the positions and cash with eligible reference rates. The app preserves gaps where those inputs are insufficient. Daily change subtracts the previous day’s value and current day’s net contribution from the current daily value. Both the daily change and the 1D chart use observed daily closes. Weekday historical points require closing prices dated that day, so holidays with no closes appear as gaps. Weekend points can carry forward the preceding Friday close. Current values can use the latest eligible prices and display their observation dates.

Time-weighted return (TWR) uses dated, valued subperiods and compounds their results. It removes the effect of deposits and withdrawals so the result measures the investment path. For a day with net external flow `C` measured at the close, the day-end convention gives the following.

```text
subperiod return = (ending value − net external flow) ÷ starting value − 1
TWR = product of (1 + subperiod return) − 1
```

A positive initial contribution to a zero-value portfolio is treated as start-of-day funding. Gaps without external flows can span consecutive valuations. Periods with negative capital or unresolved external flows are ineligible.

Money-weighted return (XIRR) uses actual days divided by 365. Deposits are negative flows from the investor's perspective, withdrawals are positive, and the final marked portfolio value is a positive terminal flow if the balance is positive. XIRR seeks an annualized rate whose discounted cash flows sum to zero. The calculation searches a bounded range for a unique detected solution. Ambiguous results, missing solutions and insufficient observations produce an unavailable value.

```text
XIRR solves sum(cash flowᵢ ÷ (1 + rate) ^ ((dayᵢ − first day) ÷ 365)) = 0
```

Drawdown measures the drop from the previous peak of the linked TWR wealth index. Benchmark comparison converts closes to the reporting currency, chooses the first common eligible date and rebases the portfolio TWR and benchmark price paths to that date. The benchmark is labeled as a price return because the app does not independently track distributions or construct a reinvested benchmark series.
