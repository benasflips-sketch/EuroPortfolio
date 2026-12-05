import { ArrowDown, ArrowUp, ChevronRight, Search, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import {
  Area, Bar, CartesianGrid, Cell, ComposedChart, Line, Pie, PieChart, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { CHART_COLORS, chartNumber, dateLabel, money, number, percent, signedClass } from './format'
import type { PageProps } from './types'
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

const tooltipStyle = {
  background: 'var(--panel)',
  borderColor: 'var(--border)',
  borderRadius: 6,
  color: 'var(--text)',
}

function formatters(data: Portfolio) {
  const { base_currency: base, number_locale: locale } = data.settings
  return {
    cash: (value: string | number | null) => money(value, base, locale),
    quantity: (value: string | number | null) => number(value, locale, 8),
    ratio: (value: string | number | null) => percent(value, locale),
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

function Statistic({ label, value, tone = '' }: { label: string; value: string; tone?: string }) {
  return (
    <div className="panel insights-stat">
      <span>{label}</span>
      <strong className={tone}>{value}</strong>
    </div>
  )
}

function HoldingDialog({ holding, data, close }: { holding: Holding; data: Portfolio; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { cash, quantity, ratio, date, localMoney } = formatters(data)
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
          </div>
          <button type="button" className="icon-button" aria-label="Close holding" onClick={() => dialog.current?.close()}>
            <X size={19} />
          </button>
        </header>
        <div className="insights-dialog-stats">
          <Statistic label="Market value" value={cash(holding.value)} />
          <Statistic label="Remaining cost basis" value={cash(holding.cost_basis)} />
          <Statistic label="Total return" value={cash(holding.total_return)} tone={signedClass(holding.total_return)} />
          <Statistic label="Portfolio weight" value={ratio(holding.weight)} />
        </div>
        <dl className="insights-holding-breakdown">
          <div><dt>Realized P&L</dt><dd className={signedClass(holding.realized)}>{cash(holding.realized)}</dd></div>
          <div><dt>Unrealized P&L</dt><dd className={signedClass(holding.unrealized)}>{cash(holding.unrealized)}</dd></div>
          <div><dt>Asset price effect</dt><dd className={signedClass(holding.asset_effect)}>{cash(holding.asset_effect)}</dd></div>
          <div><dt>Currency effect</dt><dd className={signedClass(holding.fx_effect)}>{cash(holding.fx_effect)}</dd></div>
          <div><dt>Quantity held</dt><dd>{quantity(holding.quantity)}</dd></div>
          <div><dt>Last quote date</dt><dd>{holding.price_date ? date(holding.price_date) : '—'}</dd></div>
        </dl>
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

export function Holdings({ data }: PageProps) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<{ key: 'name' | 'value' | 'weight'; ascending: boolean }>({ key: 'value', ascending: false })
  const [selected, setSelected] = useState(holdingFromLocation)
  useEffect(() => {
    function syncSelection() {
      setSelected(holdingFromLocation())
    }
    window.addEventListener('hashchange', syncSelection)
    return () => window.removeEventListener('hashchange', syncSelection)
  }, [])
  const { cash, quantity, ratio, date, localMoney } = formatters(data)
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

  function toggleSort(key: typeof sort.key) {
    setSort(current => ({ key, ascending: current.key === key ? !current.ascending : key === 'name' }))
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
      <header className="page-header">
        <div><h1>Holdings</h1><p>Open positions, acquisition costs and current valuations.</p></div>
      </header>
      <div className="insights-stats">
        <Statistic label="Open positions" value={quantity(data.holdings.length)} />
        <Statistic label="Unrealized P&L" value={cash(data.summary.unrealized)} tone={signedClass(data.summary.unrealized)} />
        <Statistic label="Realized P&L" value={cash(data.summary.realized)} tone={signedClass(data.summary.realized)} />
      </div>
      <section className="panel insights-table-panel">
        <div className="insights-panel-heading">
          <SectionTitle title="Open positions" detail={`Values and costs are reported in ${base}. Average prices use the quote currency when available.`} />
          <label className="insights-search">
            <Search size={16} aria-hidden="true" />
            <input className="field" placeholder="Search holdings" aria-label="Search holdings" value={query} onChange={event => setQuery(event.target.value)} />
          </label>
        </div>
        {holdings.length ? (
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Open positions">
            <table className="data-table insights-table insights-holdings-table">
              <thead><tr>
                {sortableHeader('name', 'Asset')}
                {sortableHeader('value', 'Market value')}
                <th scope="col">Quantity</th><th scope="col">Avg. acquisition price</th><th scope="col">Cost basis</th>
                <th scope="col">Last price</th>
                <th scope="col">Realized P&L</th><th scope="col">Unrealized P&L</th><th scope="col">Total return</th>
                {sortableHeader('weight', 'Weight')}
                <th scope="col">Currency</th><th scope="col">Sector</th>
              </tr></thead>
              <tbody>
                {holdings.map(holding => (
                  <tr key={holding.holding_key}>
                    <td>
                      <button type="button" className="insights-asset-button" onClick={() => setSelected(holding.holding_key)}>
                        <span><strong>{holding.name || holding.ticker || holding.isin}</strong><small>{[holding.ticker || holding.isin, holding.exchange].filter(Boolean).join(' · ')}</small></span>
                        <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </td>
                    <td>{cash(holding.value)}</td>
                    <td>{quantity(holding.quantity)}</td>
                    <td>{holding.average_price === null
                      ? localMoney(holding.average_cost, base, 4)
                      : localMoney(holding.average_price, holding.currency, 4)}</td>
                    <td>{cash(holding.cost_basis)}</td>
                    <td title={holding.price_date ? `Quote dated ${date(holding.price_date)}` : undefined}>
                      {localMoney(holding.price, holding.currency, 4)}
                      {holding.price_stale && <small>Prior quote</small>}
                    </td>
                    <td className={signedClass(holding.realized)}>{cash(holding.realized)}</td>
                    <td className={signedClass(holding.unrealized)}>{cash(holding.unrealized)}</td>
                    <td className={signedClass(holding.total_return)}>
                      {cash(holding.total_return)}<small>{ratio(holding.total_return_pct)}</small>
                    </td>
                    <td>{ratio(holding.weight)}</td><td>{holding.currency}</td><td>{holding.sector || '—'}</td>
                  </tr>
                ))}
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
