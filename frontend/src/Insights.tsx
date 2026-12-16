import { ArrowDown, ArrowUp, ChartCandlestick, ChevronDown, ChevronRight, Columns3, Plus, Search, X } from 'lucide-react'
import { Fragment, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import {
  Area, Bar, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { CHART_COLORS, chartNumber, dateLabel, money, number, percent, signedClass, signedMoney, signedPercent } from './format'
import { HoldingFxRate, HoldingLots, PositionPnlValue } from './HoldingLots'
import { ChangeNote } from './ChangeNote'
import { SegmentThumb } from './SegmentThumb'
import type { DecimalValue, PageProps } from './types'
import './insights.css'

type Portfolio = PageProps['data']
type Holding = Portfolio['holdings'][number]
type Allocation = Portfolio['allocation']['asset']
type Format = (value: string | number | null) => string
type ChartPoint = { period: string; [key: string]: string | number | null }
type ChartSeries = { key: string; label: string; color: string }

const allocationLabels = {
  asset: 'Asset',
  sector: 'Sector',
  country: 'Geography',
  currency: 'Currency',
} as const

const transactionLabels: Record<string, string> = {
  buy: 'Buy',
  sell: 'Sell',
  dividend: 'Dividend',
  deposit: 'Deposit',
  withdrawal: 'Withdrawal',
  fee: 'Trading fee',
  split: 'Stock split',
}

const chartVenues: Record<string, string> = {
  NASDAQ: 'NASDAQ',
  NYSE: 'NYSE',
  XNAS: 'NASDAQ',
  XNGS: 'NASDAQ',
  XNMS: 'NASDAQ',
  XNCM: 'NASDAQ',
  XNYS: 'NYSE',
}

function holdingChartLink(holding: Holding) {
  const venue = chartVenues[holding.exchange]
  return venue && holding.ticker
    ? `#market-charts?symbol=${encodeURIComponent(`${venue}:${holding.ticker}`)}`
    : '#market-charts'
}

const tooltipStyle = {
  background: 'var(--panel)',
  borderColor: 'var(--border)',
  borderRadius: 6,
  color: 'var(--text)',
}

const holdingColumns = {
  unrealized: 'Open P&L and After FX P&L',
  value: 'Market value',
  currency: 'Trading currency',
  gross_cost: 'Acquisition cost (gross)',
  local_return_pct: 'Local return',
  asset_pnl: 'Asset P&L',
  currency_pnl: 'Currency P&L',
  net_pnl: 'Lifetime P&L comparison',
  base_return_pct: 'Net base return',
  acquisition_fx_rate: 'Acquisition FX rate',
  current_fx_rate: 'Current FX rate',
  quantity: 'Quantity',
  average_price: 'Avg. acquisition price',
  cost_basis: 'Cost basis incl. buy fees',
  price: 'Last price',
  realized: 'Realized P&L comparison',
  total_return: 'Total return incl. dividends',
  gross_return_pct: 'Gross base return',
  fees: 'Trading fees',
  weight: 'Weight',
  sector: 'Sector',
} as const

type HoldingColumn = keyof typeof holdingColumns
type ComparisonColumn = 'unrealized' | 'realized' | 'net_pnl'

const comparisonContexts: Record<ComparisonColumn, string | undefined> = {
  unrealized: undefined,
  realized: 'Realized',
  net_pnl: 'Lifetime trading',
}

const columnOrder = Object.keys(holdingColumns) as HoldingColumn[]
const defaultHoldingColumns: HoldingColumn[] = [
  'unrealized', 'value', 'currency', 'gross_cost', 'local_return_pct', 'asset_pnl', 'currency_pnl', 'quantity', 'weight',
]
const legacyHoldingColumnsStorage = 'europortfolio-holdings-columns-v1'
const holdingColumnsStorage = 'europortfolio-holdings-columns-v2'

function isComparisonColumn(column: HoldingColumn): column is ComparisonColumn {
  return column === 'unrealized' || column === 'realized' || column === 'net_pnl'
}

function storedHoldingColumns() {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(holdingColumnsStorage) ?? 'null')
    if (Array.isArray(stored)) return columnOrder.filter(column => stored.includes(column))
    const legacy: unknown = JSON.parse(localStorage.getItem(legacyHoldingColumnsStorage) ?? 'null')
    if (Array.isArray(legacy)) return columnOrder.filter(column => column === 'unrealized' || legacy.includes(column))
  } catch {
    // The holdings table remains usable when browser storage is unavailable.
  }
  return defaultHoldingColumns
}

function formatters(data: Portfolio) {
  const { base_currency: base, number_locale: locale } = data.settings
  return {
    cash: (value: string | number | null) => money(value, base, locale),
    profit: (value: string | number | null) => signedMoney(value, base, locale),
    quantity: (value: string | number | null) => number(value, locale, 8),
    ratio: (value: string | number | null) => percent(value, locale),
    signedRatio: (value: string | number | null) => signedPercent(value, locale),
    date: (value: string) => dateLabel(value, data.settings),
    localMoney: (value: string | number | null, currency: string, digits?: number) =>
      money(value, currency, locale, digits),
    axisMoney: (value: number) => new Intl.NumberFormat(locale, {
      notation: 'compact', maximumFractionDigits: 1,
    }).format(value),
    period: (value: string) => data.settings.date_format !== 'iso' && /^\d{4}-\d{2}$/.test(value)
      ? new Intl.DateTimeFormat(locale, { month: 'short', year: '2-digit', timeZone: 'UTC' })
        .format(new Date(value + '-01T00:00:00Z'))
      : value,
  }
}

function Chart({
  points,
  series,
  format,
  axis = format,
  date,
  mode = 'line',
  empty,
}: {
  points: ChartPoint[]
  series: ChartSeries[]
  format: Format
  axis?: (value: number) => string
  date: (value: string) => string
  mode?: 'line' | 'bar' | 'area'
  empty: string
}) {
  const hasData = points.some(point => series.some(({ key }) => typeof point[key] === 'number'))
  if (!hasData) return <div className="insights-chart-empty">{empty}</div>

  return (
    <>
      {series.length > 1 && (
        <div className="insights-legend" aria-label="Chart series">
          {series.map(item => (
            <span key={item.key}><i style={{ backgroundColor: item.color }} />{item.label}</span>
          ))}
        </div>
      )}
      <div className="insights-plot">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 10, right: 12, bottom: 4, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 4" />
            <XAxis
              dataKey="period" tickFormatter={date} tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickMargin={10} tickLine={false} axisLine={false} minTickGap={30} interval="preserveStartEnd"
            />
            <YAxis
              tick={{ fill: 'var(--muted)', fontSize: 11 }} tickLine={false} axisLine={false}
              tickFormatter={axis} width={66} tickCount={5}
            />
            <Tooltip
              filterNull
              contentStyle={tooltipStyle}
              labelStyle={{ color: 'var(--text)' }}
              labelFormatter={value => date(String(value))}
              formatter={value => format(typeof value === 'number' ? value : null)}
            />
            {series.map(({ key, label, color }) => {
              if (mode === 'bar') {
                return <Bar key={key} dataKey={key} name={label} fill={color} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
              }
              if (mode === 'area') {
                return (
                  <Area key={key} type="linear" dataKey={key} name={label} stroke={color} fill={color}
                    fillOpacity={0.12} strokeWidth={2} dot={false} isAnimationActive={false} />
                )
              }
              const drawDots = points.filter(point => typeof point[key] === 'number').length <= 12
              return (
                <Line key={key} type="linear" dataKey={key} name={label} stroke={color}
                  connectNulls={false} strokeWidth={2} dot={drawDots ? { r: 2.5 } : false} isAnimationActive={false} />
              )
            })}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </>
  )
}

function SectionTitle({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="insights-section-title">
      <h2 className="panel-title">{title}</h2>
      {detail && <p className="muted">{detail}</p>}
    </div>
  )
}

function Statistic({ label, value, tone = '', detail }: { label: string; value: string; tone?: string; detail?: ReactNode }) {
  return (
    <div className="panel insights-stat">
      <span>{label}</span>
      <strong className={tone}>{value}</strong>
      {detail && <small className="insights-stat-note">{detail}</small>}
    </div>
  )
}

function PnlStatistic({ label, before, after, profit, beforeNote, afterNote }: {
  label: string
  before: string | null
  after: string | null
  profit: Format
  beforeNote?: ReactNode
  afterNote?: ReactNode
}) {
  return (
    <div className="panel insights-stat insights-pnl-stat">
      <span>{label}</span>
      <dl>
        <div><dt>P&L</dt><dd>{profit(before)}</dd>{beforeNote && <dd className="insights-stat-note">{beforeNote}</dd>}</div>
        <div><dt>After FX P&L</dt><dd>{profit(after)}</dd>{afterNote && <dd className="insights-stat-note">{afterNote}</dd>}</div>
      </dl>
    </div>
  )
}

function AcquisitionRate({ holding, settings }: { holding: Holding; settings: Portfolio['settings'] }) {
  const lot = holding.lots.length === 1 ? holding.lots[0] : undefined
  const hasLotRates = holding.lots.length > 0 && holding.lots.every(item => item.acquisition_fx_rate != null)
  return (
    <HoldingFxRate
      value={holding.acquisition_fx_rate} currency={holding.currency} settings={settings}
      date={lot?.acquisition_fx_date} source={lot?.acquisition_fx_source}
      stale={Boolean(lot?.acquisition_fx_date && lot.acquisition_fx_date < lot.date)}
      unavailable={hasLotRates ? 'Mixed trading currencies' : 'FX unavailable'}
    />
  )
}

function CurrentRate({ holding, settings }: { holding: Holding; settings: Portfolio['settings'] }) {
  return (
    <HoldingFxRate
      value={holding.current_fx_rate} currency={holding.currency} settings={settings}
      date={holding.current_fx_date} source={holding.current_fx_source} stale={holding.current_fx_stale}
    />
  )
}

function TradingBreakdown({ holding, profit }: { holding: Holding; profit: Format }) {
  const rows = [
    { label: 'Asset P&L', realized: holding.realized_asset_pnl, unrealized: holding.unrealized_asset_pnl, total: holding.asset_pnl },
    { label: 'Currency P&L', realized: holding.realized_currency_pnl, unrealized: holding.unrealized_currency_pnl, total: holding.currency_pnl },
    { label: 'P&L', realized: holding.realized_pnl_before_fx, unrealized: holding.unrealized_pnl_before_fx, total: holding.net_pnl_before_fx },
    { label: 'After FX P&L', realized: holding.realized, unrealized: holding.unrealized, total: holding.net_pnl },
  ]
  return (
    <section className="insights-holding-section">
      <SectionTitle title="Trading P&L" detail="P&L and After FX P&L include commissions. Asset and currency attribution is shown before fees." />
      <div className="table-scroll insights-dialog-table" tabIndex={0} role="region" aria-label="Trading P&L">
        <table className="data-table insights-table">
          <thead><tr>
            <th scope="col">Component</th><th scope="col">Realized</th><th scope="col">Unrealized</th><th scope="col">Total</th>
          </tr></thead>
          <tbody>
            {rows.map(({ label, realized, unrealized, total }) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td className={signedClass(realized)}>{profit(realized)}</td>
                <td className={signedClass(unrealized)}>{profit(unrealized)}</td>
                <td className={signedClass(total)}>{profit(total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function HoldingDialog({ holding, data, close }: { holding: Holding; data: Portfolio; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { cash, profit, quantity, ratio, signedRatio, date, localMoney } = formatters(data)
  const transactions = data.transactions.filter(transaction => (
    `${(transaction.ticker || transaction.isin || '').trim().toUpperCase()}@${(transaction.exchange || '').trim().toUpperCase()}`
      === holding.holding_key
  )).sort((left, right) => right.date.localeCompare(left.date))
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal()
  }, [])

  return (
    <dialog
      className="insights-dialog"
      ref={dialog}
      aria-labelledby="insights-holding-title"
      onClose={close}
      onClick={event => {
        if (event.target === event.currentTarget) event.currentTarget.close()
      }}
    >
      <div className="insights-dialog-content">
        <header className="insights-dialog-header">
          <div>
            <div className="insights-holding-id">{holding.ticker || holding.isin}{holding.exchange ? ` · ${holding.exchange}` : ''}</div>
            <h2 id="insights-holding-title">{holding.name || holding.ticker || holding.isin}</h2>
            <p className="muted">{[holding.asset_type, holding.sector, holding.country, holding.currency].filter(Boolean).join(' · ')}</p>
            <a className="text-button insights-holding-chart-link" href={holdingChartLink(holding)}>
              <ChartCandlestick size={15} aria-hidden="true" /> Market chart
            </a>
          </div>
          <button type="button" className="icon-button" aria-label="Close holding" onClick={() => dialog.current?.close()}>
            <X size={19} />
          </button>
        </header>
        <div className="insights-dialog-stats">
          <Statistic label="Market value" value={cash(holding.value)} />
          <Statistic label="Acquisition cost (gross)" value={cash(holding.gross_cost)} />
          <Statistic label="Quantity held" value={quantity(holding.quantity)} />
          <Statistic label="Portfolio weight" value={ratio(holding.weight)} />
        </div>
        <dl className="insights-holding-breakdown">
          <div><dt>Cost basis incl. buy fees</dt><dd>{cash(holding.cost_basis)}</dd></div>
          <div><dt>Trading fees</dt><dd>{cash(holding.fees)}</dd></div>
          <div><dt>Total return incl. dividends</dt><dd className={signedClass(holding.total_return)}>{profit(holding.total_return)}</dd></div>
          <div><dt>Last quote date</dt><dd>{holding.price_date ? date(holding.price_date) : '—'}</dd></div>
          {holding.lots.length > 0 && <>
            <div><dt>Acquisition FX rate</dt><dd><AcquisitionRate holding={holding} settings={data.settings} /></dd></div>
            <div><dt>Current FX rate</dt><dd><CurrentRate holding={holding} settings={data.settings} /></dd></div>
            <div><dt>Local return (open lots)</dt><dd className={signedClass(holding.local_return_pct)}>{signedRatio(holding.local_return_pct)}</dd></div>
            <div><dt>Net base return (open lots)</dt><dd className={signedClass(holding.base_return_pct)}>{signedRatio(holding.base_return_pct)}</dd></div>
          </>}
        </dl>
        <TradingBreakdown holding={holding} profit={profit} />
        {holding.lots.length > 0 && (
          <details className="insights-lot-disclosure">
            <summary><ChevronRight size={15} aria-hidden="true" /> Acquisition lots <small>{holding.lots.length}</small></summary>
            <HoldingLots holding={holding} settings={data.settings} />
          </details>
        )}
        <SectionTitle title="Transactions" detail={`${transactions.length} transaction${transactions.length === 1 ? '' : 's'}`} />
        {transactions.length ? (
          <div className="table-scroll insights-dialog-table" tabIndex={0} role="region" aria-label="Holding transactions">
            <table className="data-table insights-table">
              <thead><tr>
                <th scope="col">Date</th><th scope="col">Type</th><th scope="col">Quantity</th>
                <th scope="col">Unit price</th><th scope="col">Amount</th><th scope="col">Fee</th>
                <th scope="col">Tax</th><th scope="col">EUR per unit</th><th scope="col">Broker</th><th scope="col">Notes</th>
              </tr></thead>
              <tbody>
                {transactions.map(transaction => (
                  <tr key={transaction.id}>
                    <td>{date(transaction.date)}</td><td>{transactionLabels[transaction.type] || transaction.type}</td>
                    <td>{quantity(transaction.quantity)}</td><td>{localMoney(transaction.price, transaction.currency, 4)}</td>
                    <td>{localMoney(transaction.amount, transaction.currency)}</td>
                    <td>{localMoney(transaction.fee, transaction.currency)}</td><td>{localMoney(transaction.tax, transaction.currency)}</td>
                    <td>{quantity(transaction.fx_rate)}</td><td>{transaction.broker || '—'}</td>
                    <td className="insights-wrap">{transaction.notes || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="insights-chart-empty">No recorded transactions for this asset.</div>}
      </div>
    </dialog>
  )
}

function ColumnPicker({
  columns, onToggle, onReset,
}: {
  columns: HoldingColumn[]
  onToggle: (column: HoldingColumn) => void
  onReset: () => void
}) {
  return (
    <details
      className="insights-column-picker"
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
      }}
      onKeyDown={event => {
        if (event.key !== 'Escape') return
        event.currentTarget.open = false
        event.currentTarget.querySelector('summary')?.focus()
      }}
    >
      <summary className="button"><Columns3 size={16} aria-hidden="true" /> Columns <ChevronDown size={13} aria-hidden="true" /></summary>
      <div className="panel insights-column-menu">
        <fieldset>
          <legend className="sr-only">Visible holdings columns</legend>
          {columnOrder.map(column => (
            <label key={column}>
              <input type="checkbox" checked={columns.includes(column)} onChange={() => onToggle(column)} />
              {holdingColumns[column]}
            </label>
          ))}
        </fieldset>
        <button type="button" className="button" onClick={onReset}>Reset columns</button>
      </div>
    </details>
  )
}

function holdingValues(
  holding: Holding,
  settings: Portfolio['settings'],
  { cash, date, localMoney, profit, quantity, ratio, signedRatio }: ReturnType<typeof formatters>,
): Record<Exclude<HoldingColumn, ComparisonColumn>, ReactNode> {
  const base = settings.base_currency
  const positionValue = holding.value != null ? cash(holding.value) : (
    holding.price == null ? (
      <>
        <span className="insights-data-status">Price unavailable</span>
        <small><a className="text-button" href={`#settings?quote=${encodeURIComponent(holding.holding_key)}`}>Enter market price</a></small>
      </>
    ) : <span className="insights-data-status">FX unavailable</span>
  )
  return {
    value: positionValue,
    currency: holding.currency,
    gross_cost: cash(holding.gross_cost),
    local_return_pct: <span className={signedClass(holding.local_return_pct)}>{signedRatio(holding.local_return_pct)}</span>,
    asset_pnl: <span className={signedClass(holding.asset_pnl)}>{profit(holding.asset_pnl)}</span>,
    currency_pnl: <span className={signedClass(holding.currency_pnl)}>{profit(holding.currency_pnl)}</span>,
    base_return_pct: <span className={signedClass(holding.base_return_pct)}>{signedRatio(holding.base_return_pct)}</span>,
    acquisition_fx_rate: <AcquisitionRate holding={holding} settings={settings} />,
    current_fx_rate: <CurrentRate holding={holding} settings={settings} />,
    quantity: quantity(holding.quantity),
    average_price: holding.average_price === null
      ? localMoney(holding.average_cost, base, 4)
      : localMoney(holding.average_price, holding.currency, 4),
    cost_basis: cash(holding.cost_basis),
    price: (
      <span title={holding.price_date ? `Quote dated ${date(holding.price_date)}` : undefined}>
        {localMoney(holding.price, holding.currency, 4)}
        {holding.price_stale && <small>Prior quote</small>}
      </span>
    ),
    total_return: (
      <span className={signedClass(holding.total_return)}>
        {profit(holding.total_return)}<small>{signedRatio(holding.total_return_pct)}</small>
      </span>
    ),
    gross_return_pct: <span className={signedClass(holding.gross_return_pct)}>{signedRatio(holding.gross_return_pct)}</span>,
    fees: cash(holding.fees),
    weight: ratio(holding.weight),
    sector: holding.sector || '—',
  }
}

export function Holdings({ data, workspace }: PageProps) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: 'name' | 'value' | 'weight'; ascending: boolean }>({ key: 'value', ascending: false })
  const [selected, setSelected] = useState(holdingFromLocation)
  const [pickedColumns, setPickedColumns] = useState(storedHoldingColumns)
  const [expanded, setExpanded] = useState<string[]>([])
  const columns = columnOrder.filter(column => pickedColumns.includes(column))
  const columnCount = 1 + columns.length + columns.filter(isComparisonColumn).length
  useEffect(() => {
    function syncSelection() {
      setSelected(holdingFromLocation())
    }
    window.addEventListener('hashchange', syncSelection)
    return () => window.removeEventListener('hashchange', syncSelection)
  }, [])
  useEffect(() => {
    try {
      localStorage.setItem(holdingColumnsStorage, JSON.stringify(pickedColumns))
    } catch {
      // Preferences can still be changed for the current page.
    }
  }, [pickedColumns])
  const holdingFormat = formatters(data)
  const { profit, quantity } = holdingFormat
  const locale = data.settings.number_locale
  const sumOf = (values: DecimalValue[]) => values.some(value => chartNumber(value) === null)
    ? null : values.reduce((total, value) => total + Number(value), 0)
  const openValue = sumOf(data.holdings.map(holding => holding.value))
  const openCost = sumOf(data.holdings.map(holding => holding.gross_cost))
  const ratioOf = (amount: DecimalValue, cost: number | null) => {
    const numeric = chartNumber(amount)
    return numeric === null || !cost ? null : String(numeric / cost)
  }
  const sales = data.transactions.filter(row => row.type === 'sell').length
  const salesNote = sales ? `from ${sales} sale${sales === 1 ? '' : 's'}` : 'No sales yet'
  const search = query.trim().toLowerCase()
  const holdings = data.holdings.filter(holding => [
    holding.name, holding.ticker, holding.isin, holding.exchange, holding.sector, holding.currency,
  ].some(value => value?.toLowerCase().includes(search)))
    .sort((left, right) => {
      if (sort.key === 'name') {
        return left.name.localeCompare(right.name) * (sort.ascending ? 1 : -1)
      }
      const a = chartNumber(left[sort.key])
      const b = chartNumber(right[sort.key])
      if (a === null) return b === null ? 0 : 1
      if (b === null) return -1
      return (a - b) * (sort.ascending ? 1 : -1)
    })
  const selectedHolding = data.holdings.find(holding => holding.holding_key === selected)
  const base = data.settings.base_currency
  const hasMissingPrices = data.holdings.some(holding => holding.price === null)
  const hasMissingFx = holdings.some(holding => (
    (holding.price != null && holding.current_fx_rate == null)
    || holding.lots.some(lot => lot.acquisition_fx_rate == null || (lot.current_price != null && lot.current_fx_rate == null))
  ))

  function toggleSort(key: typeof sort.key) {
    setSort(current => ({ key, ascending: current.key === key ? !current.ascending : key === 'name' }))
  }

  function toggleColumn(column: HoldingColumn) {
    const removing = pickedColumns.includes(column)
    setPickedColumns(removing ? pickedColumns.filter(item => item !== column) : [...pickedColumns, column])
    if (removing && column === sort.key) setSort({ key: 'name', ascending: true })
  }

  function toggleLots(key: string) {
    setExpanded(current => current.includes(key) ? current.filter(item => item !== key) : [...current, key])
  }

  function closeHolding() {
    setSelected(null)
    if (!holdingFromLocation()) return
    const url = new URL(window.location.href)
    const params = new URLSearchParams(url.hash.split('?')[1])
    params.delete('asset')
    url.hash = params.size ? `holdings?${params}` : 'holdings'
    window.history.replaceState(window.history.state, '', url)
  }

  function sortableHeader(key: typeof sort.key, label: string) {
    const SortIcon = sort.ascending ? ArrowUp : ArrowDown
    return (
      <th scope="col" aria-sort={sort.key === key ? (sort.ascending ? 'ascending' : 'descending') : undefined}>
        <button type="button" className="insights-th-button" onClick={() => toggleSort(key)}>
          {label}{sort.key === key && <SortIcon size={13} aria-hidden="true" />}
        </button>
      </th>
    )
  }

  return (
    <div className="insights-page">
      <header className="page-header insights-holdings-header">
        <div><h1>Holdings</h1><p>Open positions, acquisition costs and current valuations.</p></div>
        <div className="insights-holdings-actions">
          <a className="button primary" href="#transactions?new=stock"><Plus size={16} aria-hidden="true" /> Add stock</a>
          <ColumnPicker columns={pickedColumns} onToggle={toggleColumn} onReset={() => setPickedColumns(defaultHoldingColumns)} />
        </div>
      </header>
      <div className="insights-stats insights-position-stats">
        <Statistic label="Open positions" value={quantity(data.holdings.length)}
          detail={openValue === null ? undefined : `${holdingFormat.cash(openValue)} market value`} />
        <PnlStatistic label="Unrealized" before={data.pnl.unrealized_pnl_before_fx} after={data.pnl.unrealized_pnl} profit={profit}
          beforeNote={<ChangeNote rate={ratioOf(data.pnl.unrealized_pnl_before_fx, openCost)} locale={locale} />}
          afterNote={<ChangeNote rate={ratioOf(data.pnl.unrealized_pnl, openCost)} locale={locale} />} />
        <PnlStatistic label="Realized" before={data.pnl.realized_pnl_before_fx} after={data.pnl.realized_pnl} profit={profit}
          beforeNote={salesNote} afterNote={salesNote} />
      </div>
      <section className="panel insights-table-panel insights-position-panel">
        <div className="insights-panel-heading">
          <SectionTitle title="Open positions" detail={`Values in ${base}. P&L uses acquisition FX. After FX P&L includes currency movements. Both include fees.`} />
          <label className="insights-search">
            <Search size={16} aria-hidden="true" />
            <input className="field" placeholder="Search holdings" aria-label="Search holdings" value={query} onChange={event => setQuery(event.target.value)} />
          </label>
        </div>
        {hasMissingPrices && workspace === 'real' && (
          <div className="insights-data-note">
            {data.market_data.connected
              ? data.market_data.issues[0] ?? 'A holding needs a market quote before its value and P&L can appear.'
              : 'Your trade is saved. Connect Twelve Data to fetch current prices, or enter a market price below.'}
            <a href="#settings" className="text-button">{data.market_data.connected ? 'Check quote status' : 'Set up market updates'}</a>
          </div>
        )}
        {hasMissingFx && (
          <div className="insights-data-note">
            Some exchange rates are missing. Values and returns that require those rates stay blank.
            <a href="#settings" className="text-button">Manage FX rates</a>
          </div>
        )}
        {holdings.length ? (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Open positions">
            <table className="data-table insights-table insights-holdings-table">
              <thead><tr>
                {sortableHeader('name', 'Asset')}
                {columns.map(column => (
                  <Fragment key={column}>
                    {isComparisonColumn(column) ? (
                      <>
                        <th scope="col" className="insights-pnl-column">
                          P&amp;L{comparisonContexts[column] && <small>{comparisonContexts[column]}</small>}
                        </th>
                        <th scope="col" className="insights-pnl-column">
                          After FX P&amp;L{comparisonContexts[column] && <small>{comparisonContexts[column]}</small>}
                        </th>
                      </>
                    ) : column === 'value' || column === 'weight'
                      ? sortableHeader(column, holdingColumns[column])
                      : <th scope="col">{holdingColumns[column]}</th>}
                  </Fragment>
                ))}
              </tr></thead>
              <tbody>
                {holdings.map(holding => {
                  const cells = holdingValues(holding, data.settings, holdingFormat)
                  const comparisons = {
                    unrealized: [
                      { value: holding.unrealized_pnl_before_fx, returnPct: holding.unrealized_return_before_fx_pct },
                      { value: holding.unrealized, returnPct: holding.base_return_pct },
                    ],
                    realized: [{ value: holding.realized_pnl_before_fx }, { value: holding.realized }],
                    net_pnl: [{ value: holding.net_pnl_before_fx }, { value: holding.net_pnl }],
                  }
                  const lotsOpen = expanded.includes(holding.holding_key)
                  const lotsId = `holding-lots-${encodeURIComponent(holding.holding_key)}`
                  const lotCount = holding.lots.length
                  return (
                    <Fragment key={holding.holding_key}>
                      <tr>
                        <td>
                          <button type="button" className="insights-asset-button" onClick={() => setSelected(holding.holding_key)}>
                            <span><strong>{holding.name || holding.ticker || holding.isin}</strong><small>{[holding.ticker || holding.isin, holding.exchange].filter(Boolean).join(' · ')}</small></span>
                            <ChevronRight size={14} aria-hidden="true" />
                          </button>
                          {lotCount > 1 && (
                            <button
                              className="insights-lots-toggle" type="button" aria-expanded={lotsOpen} aria-controls={lotsId}
                              onClick={() => toggleLots(holding.holding_key)}
                            >
                              <ChevronRight size={12} aria-hidden="true" /> {lotCount} lots
                            </button>
                          )}
                        </td>
                        {columns.map(column => isComparisonColumn(column)
                          ? <Fragment key={column}>
                            {comparisons[column].map((comparison, index) => (
                              <td className="insights-pnl-column" key={index}>
                                <PositionPnlValue {...comparison} settings={data.settings} />
                              </td>
                            ))}
                          </Fragment>
                          : <td key={column}>{cells[column]}</td>)}
                      </tr>
                      {lotCount > 1 && (
                        <tr id={lotsId} className="insights-expanded-row" hidden={!lotsOpen}>
                          <td colSpan={columnCount}>
                            {lotsOpen && (
                              <div className="insights-row-lots">
                                <HoldingLots holding={holding} settings={data.settings} />
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state insights-empty">
            <strong>{search ? 'No matching holdings' : 'No open positions'}</strong>
            <p>{search ? 'Try another asset name, ticker or sector.' : 'Add or import a buy transaction to see the position here.'}</p>
            {search && <button type="button" className="button" onClick={() => setQuery('')}>Clear search</button>}
          </div>
        )}
      </section>
      {selectedHolding && <HoldingDialog holding={selectedHolding} data={data} close={closeHolding} />}
    </div>
  )
}

function holdingFromLocation() {
  const [page, query] = window.location.hash.split('?')
  return page === '#holdings' ? new URLSearchParams(query).get('asset') : null
}

function AllocationChart({ items, cash, ratio }: { items: Allocation; cash: Format; ratio: Format }) {
  const chartItems = items.map((item, index) => ({
    ...item, amount: Math.abs(chartNumber(item.value) ?? 0), color: CHART_COLORS[index % CHART_COLORS.length],
  }))

  if (!items.length) return <div className="insights-chart-empty">Allocation appears when positions can be valued.</div>
  return (
    <div className="insights-allocation">
      <div className="insights-pie">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={chartItems} nameKey="name" dataKey="amount" innerRadius="57%" outerRadius="82%"
              paddingAngle={chartItems.length > 1 ? 2 : 0} stroke="none" isAnimationActive={false}>
              {chartItems.map(item => <Cell key={item.name} fill={item.color} />)}
            </Pie>
            <Tooltip
              contentStyle={tooltipStyle}
              itemStyle={{ color: 'var(--text)' }}
              formatter={(_, name) => cash(chartItems.find(item => item.name === name)?.value ?? null)}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="insights-allocation-list">
        {chartItems.map(item => (
          <li key={item.name}>
            <span><i style={{ backgroundColor: item.color }} />{item.name}</span>
            <span className="insights-allocation-value">{ratio(item.weight)}<small>{cash(item.value)}</small></span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Analytics({ data }: PageProps) {
  const [breakdown, setBreakdown] = useState<keyof typeof allocationLabels>('asset')
  const [selected, setSelected] = useState<string | null>(null)
  const { cash, ratio, date, period, axisMoney } = formatters(data)
  const { benchmark_ticker, benchmark_exchange, base_currency } = data.settings
  const benchmarkName = [benchmark_ticker, benchmark_exchange].filter(Boolean).join(' · ')
  const performance = data.history.map(point => ({
    period: point.date,
    realized: chartNumber(point.realized),
    unrealized: chartNumber(point.unrealized),
    drawdown: chartNumber(point.drawdown),
    benchmark: chartNumber(point.benchmark),
    portfolio: chartNumber(point.benchmark_portfolio),
  }))
  const deposits = data.contributions.map(point => ({ period: point.month, amount: chartNumber(point.amount) }))
  const income = data.dividends.monthly.map(point => ({ period: point.name, net: chartNumber(point.net) }))
  const active = data.asset_performance.find(holding => holding.holding_key === selected)

  return (
    <div className="insights-page">
      <header className="page-header">
        <div><h1>Analytics</h1><p>Portfolio allocation, cash flows and investment performance.</p></div>
      </header>
      <div className="insights-stats">
        <Statistic label="Time-weighted return" value={ratio(data.summary.twr)} tone={signedClass(data.summary.twr)} />
        <Statistic label="Money-weighted return (XIRR)" value={ratio(data.summary.xirr)} tone={signedClass(data.summary.xirr)} />
        <Statistic label="Currency effect" value={cash(data.summary.fx_effect)} tone={signedClass(data.summary.fx_effect)} />
      </div>
      <div className="insights-grid">
        <section className="panel insights-panel">
          <SectionTitle title="Portfolio allocation" detail={breakdown === 'currency'
            ? 'Positions and cash grouped by currency. Weights use absolute exposures.'
            : undefined} />
          <div className="insights-segment" aria-label="Allocation grouping">
            <SegmentThumb />
            {Object.entries(allocationLabels).map(([key, title]) => (
              <button type="button" key={key} aria-pressed={key === breakdown} onClick={() => setBreakdown(key as keyof typeof allocationLabels)}>
                {title}
              </button>
            ))}
          </div>
          <AllocationChart items={data.allocation[breakdown]} cash={cash} ratio={ratio} />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Benchmark comparison" detail={benchmarkName
            ? `Portfolio time-weighted return and ${benchmarkName} price return in ${base_currency}.`
            : 'Choose a benchmark in Settings to compare its price return with the portfolio.'} />
          {data.benchmark_start && <p className="insights-chart-note">Common start {date(data.benchmark_start)}</p>}
          <Chart
            points={performance} empty="A comparison requires overlapping valuations and benchmark prices."
            series={[
              { key: 'portfolio', label: 'Portfolio', color: CHART_COLORS[0] },
              { key: 'benchmark', label: benchmarkName || 'Benchmark', color: CHART_COLORS[1] },
            ]}
            format={ratio} date={date}
          />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Historical gains" detail={`Realized and unrealized gains in ${base_currency}`} />
          <Chart
            points={performance} empty="Gains will appear when recorded activity can be valued."
            series={[
              { key: 'realized', label: 'Realized P&L', color: CHART_COLORS[0] },
              { key: 'unrealized', label: 'Unrealized P&L', color: CHART_COLORS[1] },
            ]}
            format={cash} axis={axisMoney} date={date}
          />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Portfolio drawdown" detail="Decline from the previous peak in time-weighted performance" />
          <Chart
            points={performance} empty="Drawdown requires a complete return series."
            series={[{ key: 'drawdown', label: 'Drawdown', color: 'var(--negative)' }]}
            format={ratio} date={date} mode="area"
          />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Monthly contributions" detail={`Deposits less withdrawals in ${base_currency}`} />
          <Chart
            points={deposits} empty="Deposits and withdrawals will appear here."
            series={[{ key: 'amount', label: 'Net contributions', color: CHART_COLORS[0] }]}
            format={cash} axis={axisMoney} date={period} mode="bar"
          />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Dividend history" detail={`Confirmed net dividends in ${base_currency}`} />
          <Chart
            points={income} empty="Confirmed dividend income will appear here."
            series={[{ key: 'net', label: 'Net dividends', color: CHART_COLORS[2] }]}
            format={cash} axis={axisMoney} date={period} mode="bar"
          />
        </section>
      </div>
      <section className="panel insights-table-panel">
        <div className="insights-panel-heading">
          <SectionTitle title="Asset performance" detail="Realized and unrealized results for open and closed positions." />
        </div>
        {data.asset_performance.length > 0 ? (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Asset performance">
            <table className="data-table insights-table">
              <thead><tr>
                <th scope="col">Asset</th><th scope="col">Realized P&L</th><th scope="col">Unrealized P&L</th>
                <th scope="col">Price effect</th><th scope="col">Currency effect</th><th scope="col">Total return</th>
              </tr></thead>
              <tbody>
                {data.asset_performance.map(holding => (
                  <tr key={holding.holding_key}>
                    <td><button type="button" className="insights-asset-button" onClick={() => setSelected(holding.holding_key)}>
                      <span><strong>{holding.ticker || holding.isin}</strong><small>{holding.name}</small></span>
                      <ChevronRight size={14} aria-hidden="true" />
                    </button></td>
                    {[holding.realized, holding.unrealized, holding.asset_effect, holding.fx_effect, holding.total_return]
                      .map((value, index) => <td className={signedClass(value)} key={index}>{cash(value)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="empty-state insights-empty">Add a trade to see individual asset performance.</div>}
      </section>
      {active && <HoldingDialog holding={active} data={data} close={() => setSelected(null)} />}
    </div>
  )
}

export function Dividends({ data }: PageProps) {
  const [group, setGroup] = useState<'monthly' | 'yearly'>('monthly')
  const { cash, quantity, date, period, axisMoney, localMoney } = formatters(data)
  const { dividends, settings } = data
  const entries = [...dividends.entries].sort((left, right) => right.date.localeCompare(left.date))
  const grouped = dividends[group].map(item => ({ period: item.name, net: chartNumber(item.net) }))

  return (
    <div className="insights-page">
      <header className="page-header">
        <div><h1>Dividends</h1><p>Track distributions, withholding taxes and converted income.</p></div>
      </header>
      <div className="insights-stats">
        <Statistic label="Historical gross dividends" value={cash(dividends.gross)} />
        <Statistic label="Total withholding tax" value={cash(dividends.tax)} />
        <Statistic label="Historical net dividends" value={cash(dividends.net)} />
      </div>
      <div className="insights-grid">
        <section className="panel insights-panel">
          <div className="insights-panel-heading">
            <SectionTitle title="Dividend income" detail={`Confirmed net income in ${settings.base_currency}`} />
            <div className="insights-segment" aria-label="Dividend reporting period">
              <SegmentThumb />
              <button type="button" aria-pressed={group === 'monthly'} onClick={() => setGroup('monthly')}>Monthly</button>
              <button type="button" aria-pressed={group === 'yearly'} onClick={() => setGroup('yearly')}>Annual</button>
            </div>
          </div>
          <Chart
            points={grouped} empty="Record a confirmed dividend to see income over time."
            series={[{ key: 'net', label: 'Net income', color: CHART_COLORS[0] }]}
            format={cash} axis={axisMoney} date={period} mode="bar"
          />
        </section>
        <section className="panel insights-panel">
          <SectionTitle title="Income by asset" detail={`Confirmed distributions in ${settings.base_currency}`} />
          {dividends.by_asset.length ? (
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Dividend income by asset">
              <table className="data-table insights-table">
                <thead><tr><th scope="col">Asset</th><th scope="col">Gross</th><th scope="col">Tax</th><th scope="col">Fees</th><th scope="col">Net</th></tr></thead>
                <tbody>
                  {dividends.by_asset.map(item => (
                    <tr key={item.name}>
                      <td>{item.name}</td><td>{cash(item.gross)}</td><td>{cash(item.tax)}</td>
                      <td>{cash(item.fee)}</td><td>{cash(item.net)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="insights-chart-empty">Recorded income will appear here by asset.</div>}
        </section>
      </div>
      <section className="panel insights-table-panel">
        <div className="insights-panel-heading">
          <SectionTitle title="Distribution history" detail={`Original amounts and their ${settings.base_currency} conversions`} />
        </div>
        {entries.length ? (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Distribution history">
            <table className="data-table insights-table">
              <thead><tr>
                <th scope="col">Date</th><th scope="col">Asset</th><th scope="col">Status</th><th scope="col">Gross</th>
                <th scope="col">Tax</th><th scope="col">Fees</th><th scope="col">Net</th><th scope="col">EUR per unit</th>
                <th scope="col">Gross ({settings.base_currency})</th><th scope="col">Tax ({settings.base_currency})</th>
                <th scope="col">Fees ({settings.base_currency})</th>
                <th scope="col">Net ({settings.base_currency})</th>
              </tr></thead>
              <tbody>
                {entries.map(entry => (
                  <tr key={entry.id}>
                    <td>{date(entry.date)}</td>
                    <td><strong>{entry.ticker || entry.name || '—'}</strong>{entry.ticker && entry.name && <small>{entry.name}</small>}</td>
                    <td><span className="insights-distribution-status" data-status={entry.status}>
                      {entry.status === 'estimated' ? 'Estimated' : 'Confirmed'}
                    </span></td>
                    <td>{localMoney(entry.gross, entry.currency)}</td><td>{localMoney(entry.tax, entry.currency)}</td>
                    <td>{localMoney(entry.fee, entry.currency)}</td>
                    <td>{localMoney(entry.net, entry.currency)}</td><td>{quantity(entry.fx_rate)}</td>
                    <td>{cash(entry.gross_base)}</td><td>{cash(entry.tax_base)}</td><td>{cash(entry.fee_base)}</td>
                    <td>{cash(entry.net_base)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state insights-empty">
            <strong>No dividends recorded</strong>
            <p>Add a dividend transaction to track the distribution and any withholding tax.</p>
          </div>
        )}
      </section>
    </div>
  )
}
