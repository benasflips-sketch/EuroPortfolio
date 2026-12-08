# Financial calculation methodology

EuroPortfolio uses Decimal arithmetic to track the ledger and value it in the chosen reporting currency. Rounding for display does not change stored amounts. These calculations are for portfolio recordkeeping. Cost-basis choices, realized gains and withholding can be treated differently under local tax rules.

## Currency and execution

A stored rate `r(C, t)` gives EUR per unit of currency `C` on date `t`. EUR has a rate of 1. In holdings, an FX quote `X(C, B, t)` gives units of trading currency `C` per one unit of reporting currency `B`. This is the reciprocal of the multiplier used to convert a trading amount to the reporting currency.

```text
FX quote X(C, B, t) = r(B, t) ÷ r(C, t)
reporting amount = original amount ÷ X(C, B, t)
```

A recorded execution rate supplies the transaction currency’s EUR-per-unit rate for that transaction. When the rate is left blank, the app looks up the applicable dated reference rate and saves it when available. Rate corrections attached to a transaction are explicit edits. Updating the rate cache or changing the reporting currency keeps saved execution rates and original trade amounts intact. A record created without an available rate can use a historical rate supplied later.

The app can use the latest eligible observation on or before the requested date, within seven calendar days. This covers weekends and many holidays. Holdings shows the observation date, using the older date when a cross rate depends on observations for two currencies. An older or missing rate leaves the affected calculation unavailable. The app cannot value a historical transaction using a newer rate. The quote in a reporting currency other than EUR also depends on the dated reference rate for that reporting currency.

GBP is British pounds and GBX is British pence. For trades and closes, 100 GBX equals 1 GBP. The app keeps the original trading unit and derives EUR per GBX from EUR per GBP divided by 100. Cash and exposure treat both units as GBP. Reporting currencies and the FX provider use GBP.

## Cost basis and trade gains

Each purchase creates an acquisition lot with its own date, quantity, unit price, execution FX and commission. Gross acquisition cost covers the purchase price. Commission is added when calculating the lot's net cost basis.

```text
gross buy or sale = quantity × unit price
gross acquisition cost = gross buy ÷ acquisition FX quote
net cost basis = gross acquisition cost + converted buy commission
net sale proceeds = converted gross sale − converted sale commission
net realized P&L = net sale proceeds − net cost basis relieved
net unrealized P&L = current position value − remaining net cost basis
average acquisition cost = remaining net cost basis ÷ shares held
```

FIFO relieves the oldest eligible lot first, prorating its basis and acquisition commission for a partial sale. Weighted-average accounting relieves the same proportion of each open lot and retains each lot’s execution rate for attribution. Transactions on the same date are applied in ledger insertion order. Ledger validation prevents a sale that exceeds the position at that point. A split multiplies the remaining share quantity and divides the acquisition price per share by the split ratio, preserving total basis.

## Gross asset and currency P&L

For an acquisition lot with quantity `q`, use local purchase price `P₀`, local terminal price `P₁`, acquisition FX quote `X₀`, and terminal FX quote `X₁`. An open lot uses the valuation price and FX quote. A realized portion uses the sale price and sale-date FX quote. Prices in GBP and GBX are expressed in the same unit before comparison. When a quote or sale uses a different currency from the lot, the engine uses terminal-date FX to express both the price and FX quote in the lot’s original currency.

```text
gross acquisition cost = q × P₀ ÷ X₀
terminal value = q × P₁ ÷ X₁
gross asset P&L = q × (P₁ − P₀) ÷ X₀
gross currency P&L = q × P₁ × (1 ÷ X₁ − 1 ÷ X₀)
gross total P&L = terminal value − gross acquisition cost
                = gross asset P&L + gross currency P&L
gross reporting-currency return = gross total P&L ÷ gross acquisition cost
local-currency return = (P₁ − P₀) ÷ P₀
```

Return ratios are displayed as percentages. The asset effect holds FX at the acquisition rate. The currency effect applies the FX movement to the full terminal local value. That assigns the interaction between price and FX movements to the currency effect. Calculations use Decimal arithmetic and reconcile gross asset and currency P&L before rounding values for display. A holding’s gross asset and currency P&L cover its realized and unrealized trading results. The **P&L** column uses the asset price gain or loss at the acquisition exchange rate and subtracts the applicable buy and sell commissions. **After FX P&L** also includes changes in exchange rates. Both use the same commissions converted at their execution rates. Holding P&L excludes dividends, which are reported separately. Holding return percentages measure the open position. Gross return uses gross acquisition cost, and net reporting-currency return divides its net unrealized P&L by the remaining fee-inclusive basis. An effective acquisition FX quote uses the remaining original gross cost in trading units divided by the remaining gross cost in the reporting currency. This quote is available when the open lots and the holding’s quoted price share the same economic currency. The lot table can still show each lot’s individual acquisition FX and currency.

### Worked example

One share costs USD 100 when EUR 1 buys USD 1.05. It is later worth USD 110 when EUR 1 buys USD 1.15.

| Measure | Rounded result |
| --- | ---: |
| Gross acquisition cost | €95.24 |
| Current value | €95.65 |
| Gross asset P&L | +€9.52 |
| Gross currency P&L | −€9.11 |
| Gross total P&L | +€0.41 |
| Gross return in EUR | +0.43% |
| Local-currency return in USD | +10.00% |

## Cash, dividends and portfolio value

The ledger keeps cash balances in currency units, normalizing GBX cash to GBP. Deposits and withdrawals are external flows. Buys debit cash, sales credit net proceeds, standalone trading fees debit cash, and confirmed dividends credit cash after withholding and any dividend fee. A split does not affect cash.

```text
dividend income for attribution = gross dividend − withheld tax
net cash dividend = dividend income for attribution − dividend fee
net contributions = historical converted deposits − historical converted withdrawals
portfolio value = sum of current position values + converted cash balances
net portfolio P&L = portfolio value − net contributions
net portfolio P&L = gross asset P&L + gross position currency P&L + cash FX
                    + dividends after withholding − all fees
simple return = net portfolio P&L ÷ net contributions
```

Each confirmed dividend uses its payment-date FX rate. Estimated dividends appear separately. Cash FX equals the reporting value of remaining cash minus its reporting-currency ledger value, which records cash movements converted on their execution dates. The portfolio's currency effect adds cash FX to realized and unrealized gross currency P&L on positions.

The dashboard’s **P&L** adds confirmed dividends after withholding to gross asset P&L and subtracts commissions, dividend fees, and standalone fees. **After FX P&L** also includes the currency effect on positions and cash. The waterfall shows each component of net portfolio P&L. Portfolio value already reflects the cash from confirmed dividends and the cost of fees. Deposits and withdrawals alter the capital balance. Their converted amounts offset portfolio value when calculating net portfolio P&L.

A holding’s portfolio weight divides its market value by total portfolio value. Asset, sector and geographic allocations use the total of positions with values available. Currency exposure adds positions and cash per currency, then divides the absolute net value by the sum of absolute net currency exposures. Missing or zero denominators can make percentages unavailable.

## Historical values and return measures

For a historical point, replay the transactions through that date, value the remaining shares with eligible closes and convert the positions and cash with eligible reference rates. The app preserves gaps where those inputs are insufficient. Historical asset and currency P&L combine realized and unrealized effects as of each date, with cash FX included in the currency series. Daily change subtracts the previous day’s value and current day’s net contribution from the current daily value. Both the daily change and the 1D chart use observed daily closes. Weekday historical points require closing prices dated that day, so holidays with no closes appear as gaps. Weekend points can carry forward the preceding Friday close. Current values can use the latest eligible prices and display their observation dates.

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
