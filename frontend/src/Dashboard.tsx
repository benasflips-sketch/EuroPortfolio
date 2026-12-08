import { lazy, Suspense, useId, useState } from 'react'
import { ArrowDownRight, ArrowRight, ArrowUpRight, ChartNoAxesCombined, CircleAlert, FlaskConical, Plus } from 'lucide-react'
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { chartNumber, dateLabel, money, percent, signedClass, signedMoney, signedPercent } from './format'
import { historyTicks, PERIODS, selectHistory } from './history'
import type { Period } from './history'
import type { DecimalValue, PageProps } from './types'

const PnLCharts = lazy(() => import('./PnLCharts'))

function Metric({ label, value, detail, detailTone = '' }: {
  label: string
  value: string
  detail: string
  detailTone?: string
}) {
  return <div className="metric">
    <dt>{label}</dt>
    <dd className="metric-value">{value}</dd>
    <dd className={`metric-note ${detailTone}`}>{detail}</dd>
  </div>
}

function HoldingPnl({ amount, rate, currency, locale }: {
  amount: DecimalValue
  rate: DecimalValue
  currency: string
  locale: string
}) {
  return <td className={signedClass(amount)}>
    {amount === null
      ? <span aria-label="Required price or exchange rate unavailable" title="Required price or exchange rate unavailable">—</span>
      : signedMoney(amount, currency, locale)}
    {rate !== null && <small className="overview-pnl-detail">{signedPercent(rate, locale)}</small>}
  </td>
}

function ValueChart({ data, period, setPeriod }: Pick<PageProps, 'data'> & {
  period: Period
  setPeriod: (period: Period) => void
}) {
  const fillId = useId()
  const { base_currency: currency, number_locale: locale } = data.settings
  const { summary } = data
  const dailyTone = signedClass(summary.daily_change)
  const DailyArrow = dailyTone === 'positive' ? ArrowUpRight : dailyTone === 'negative' ? ArrowDownRight : null
  const chartData = selectHistory(data.history, data.summary.as_of, period).map((point) => ({
    ...point, chartValue: chartNumber(point.value), chartContributions: chartNumber(point.net_contributions),
  }))
  const values = chartData.filter((point) => point.chartValue !== null)
  const isEmpty = data.transactions.length === 0
  const shortDate = new Intl.DateTimeFormat(locale, {
    month: 'short', day: period === '1D' || period === '1W' || period === '1M' ? 'numeric' : undefined,
    year: period === 'ALL' && chartData[0]?.date.slice(0, 4) !== data.summary.as_of.slice(0, 4) ? '2-digit' : undefined,
    timeZone: 'UTC',
  })
  const axisMoney = new Intl.NumberFormat(locale, { notation: 'compact', style: 'currency', currency, maximumFractionDigits: 1 })

  return <section className="dashboard-chart" aria-label="Portfolio value">
    <div className="panel-heading chart-heading">
      <div className="portfolio-balance">
        <h2 className="panel-title">Total portfolio value</h2>
        <p className="balance-value">{money(summary.value, currency, locale)}</p>
        <div className="balance-change">
          <span>Daily change</span>
          {summary.daily_change === null ? <span>Previous valuation required</span> : <strong className={dailyTone}>
            {DailyArrow && <DailyArrow size={14} aria-hidden="true" />}
            {signedMoney(summary.daily_change, currency, locale)}
            {summary.daily_change_pct !== null && <span>({signedPercent(summary.daily_change_pct, locale)})</span>}
          </strong>}
        </div>
      </div>
      <div className="period-control" role="group" aria-label="Portfolio chart time range" title="Applies to portfolio value and historical P&L">
        {PERIODS.map((item) => <button key={item} type="button" aria-pressed={period === item} onClick={() => setPeriod(item)}>{item}</button>)}
      </div>
    </div>
    {values.length > 0
      ? <div className="value-plot" role="figure" aria-label={`Portfolio valuation for ${period}`}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ left: 0, right: 22, top: 16, bottom: 4 }}>
            <defs>
              <linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-primary)" stopOpacity={0.17} />
                <stop offset="100%" stopColor="var(--chart-primary)" stopOpacity={0.015} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <YAxis width={67} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={(value: number) => axisMoney.format(value)} tickMargin={11} domain={['auto', 'auto']} />
            <XAxis dataKey="date" ticks={historyTicks(chartData, period)} tickLine={false} axisLine={false} tickMargin={12} minTickGap={18}
              interval="preserveStartEnd" tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={(value: string) => shortDate.format(new Date(`${value}T00:00:00Z`))} />
            <Tooltip isAnimationActive={false} cursor={{ stroke: 'var(--chart-secondary)', strokeDasharray: '3 3' }}
              content={({ active, payload, label }) => {
                if (!active || !payload?.length) return null
                const row = chartData.find((point) => point.date === label)
                if (!row) return null
                return <div className="chart-tooltip">
                  <strong>{dateLabel(row.date, data.settings)}</strong>
                  <div><i className="legend-line valuation-line" />Portfolio value <b>{money(row.value, currency, locale)}</b></div>
                  <div><i className="legend-line contribution-line" />Net contributions <b>{money(row.net_contributions, currency, locale)}</b></div>
                </div>
              }} />
            <Area type="linear" dataKey="chartValue" stroke="var(--chart-primary)" strokeWidth={2}
              fill={`url(#${fillId})`} fillOpacity={1} connectNulls={false} isAnimationActive={false}
              dot={values.length === 1 ? { r: 4, fill: 'var(--chart-primary)' } : false}
              activeDot={{ r: 4, fill: 'var(--chart-primary)', stroke: 'var(--panel)', strokeWidth: 2 }} />
            <Line type="linear" dataKey="chartContributions" stroke="var(--chart-secondary)" strokeWidth={1.4}
              strokeDasharray="4 4" dot={false} connectNulls={false} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      : <div className="value-plot chart-empty">
        <div className="empty-chart-grid" aria-hidden="true"><div /><div /><div /><div /><div /></div>
        <div className="chart-empty-content">
          <ChartNoAxesCombined aria-hidden size={24} strokeWidth={1.5} />
          <strong>{isEmpty ? 'Your portfolio history starts here' : 'No valuations in this range'}</strong>
          <p>{isEmpty ? 'Add your first transaction to start tracking portfolio value.' : 'Valuations require asset prices and currency rates for the selected dates.'}</p>
          {isEmpty ? <a href="#transactions?new=1" className="text-button">Add a transaction <ArrowRight size={14} /></a>
            : <a href="#settings" className="text-button">Manage market data <ArrowRight size={14} /></a>}
        </div>
      </div>}
    <div className="chart-footer">
      <span><i className="legend-line valuation-line" /> Portfolio value</span>
      <span><i className="legend-line contribution-line" /> Net contributions</span>
      {values.length > 0 && values.length !== chartData.length && <span className="chart-gap-note">Gaps indicate missing data</span>}
    </div>
  </section>
}

function Allocation({ data }: Pick<PageProps, 'data'>) {
  const [view, setView] = useState<'asset' | 'currency'>('asset')
  const { base_currency: currency, number_locale: locale } = data.settings
  const entries = data.allocation[view]
    .filter((entry) => (chartNumber(entry.value) ?? 0) !== 0)
    .sort((a, b) => Math.abs(Number(b.value)) - Math.abs(Number(a.value)))
  const visible = entries.slice(0, entries.length > 6 ? 5 : 6)
  const remaining = entries.slice(visible.length)
  if (remaining.length > 0) {
    const value = remaining.reduce((sum, item) => sum + Number(item.value), 0)
    const weight = remaining.every((item) => item.weight !== null)
      ? remaining.reduce((sum, item) => sum + Number(item.weight), 0).toString() : null
    visible.push({ name: 'Other', value: value.toString(), weight })
  }

  return <section className="panel allocation-panel">
    <div className="panel-heading">
      <h2 className="panel-title">{view === 'asset' ? 'Allocation' : 'Currency exposure'}</h2>
      <div className="small-segment" role="group" aria-label="Group portfolio allocation by">
        <button type="button" aria-pressed={view === 'asset'} onClick={() => setView('asset')}>Assets</button>
        <button type="button" aria-pressed={view === 'currency'} onClick={() => setView('currency')}>Currencies</button>
      </div>
    </div>
    {visible.length ? <ul className="allocation-list">
      {visible.map((row) => <li key={row.name} title={money(row.value, currency, locale)}>
        <div><span>{row.name}</span><strong>{percent(row.weight, locale, 1)}</strong></div>
        <div className="allocation-track" aria-hidden><span style={{ width: `${Math.min(100, Math.abs(Number(row.weight) * 100))}%` }} /></div>
      </li>)}
    </ul> : <div className="allocation-empty"><strong>No allocation yet</strong><p>Positions appear here once they can be valued.</p></div>}
    <div className="allocation-footer">
      <span>{view === 'asset' ? 'Share of position value' : 'Share of gross currency exposure'}</span>
      <a href="#analytics" className="text-button">Analytics <ArrowRight size={13} /></a>
    </div>
  </section>
}

export function Dashboard(props: PageProps) {
  const [period, setPeriod] = useState<Period>('6M')
  const { data, workspace, setWorkspace } = props
  const { summary, settings, holdings, pnl } = data
  const { base_currency: currency, number_locale: locale } = settings
  const top = [...holdings].sort((a, b) => (chartNumber(b.value) ?? -Infinity) - (chartNumber(a.value) ?? -Infinity)).slice(0, 5)
  const hasMissingMarketPrice = holdings.some(holding => holding.price === null)
  const signedValue = (value: DecimalValue) => signedMoney(value, currency, locale)
  const moneyValue = (value: DecimalValue) => money(value, currency, locale)
  const priorFxDate = [
    ...holdings.filter((holding) => holding.current_fx_stale && holding.current_fx_rate !== null).map((holding) => holding.current_fx_date),
    ...summary.cash_breakdown.filter((entry) => entry.fx_stale && entry.value !== null).map((entry) => entry.fx_date),
  ]
    .filter((date): date is string => date !== null)
    .sort()[0]

  return <div className="dashboard">
    <section className="page-header dashboard-header">
      <div>
        <h1>Portfolio overview</h1>
        <p>Valuation as of {dateLabel(summary.as_of, settings)}
          {workspace === 'real' && data.market_data && <> · <a className="text-button" href="#settings">
            {!data.market_data.connected ? 'Set up market updates'
              : data.market_data.stream?.state === 'live' ? 'Live quotes'
              : data.market_data.issues.length || data.market_data.stream?.state === 'fallback' ? 'Market updates need attention' : 'Market updates'}
          </a></>}
        </p>
      </div>
      <div className="dashboard-actions">
        {workspace === 'real' && <button className="text-button demo-entry" type="button" onClick={() => setWorkspace('demo')}>
          <FlaskConical size={15} strokeWidth={1.7} /> Explore demo
        </button>}
        <a href="#transactions?new=stock" className="button primary"><Plus size={16} /> Add stock</a>
      </div>
    </section>
    {summary.missing.length > 0 && <div className="valuation-alert" role="status">
      <CircleAlert size={18} /><div><strong>Valuation data is incomplete</strong><p>{summary.missing.slice(0, 3).join(' · ')}{summary.missing.length > 3 && ` · +${summary.missing.length - 3} more`}</p></div>
      <a href={hasMissingMarketPrice ? '#holdings' : '#settings'} className="text-button">
        {hasMissingMarketPrice ? 'Check prices' : 'Manage data'} <ArrowRight size={15} />
      </a>
    </div>}
    <div className="panel dashboard-overview">
      <ValueChart data={data} period={period} setPeriod={setPeriod} />
      <section className="portfolio-summary" aria-labelledby="portfolio-summary-title">
        <h2 className="panel-title" id="portfolio-summary-title">Portfolio summary</h2>
        <dl>
          <Metric label="Net contributions" value={moneyValue(summary.net_contributions)} detail="Deposits less withdrawals" />
          <Metric label="Net P&L" value={signedValue(pnl.net_pnl_before_fx)} detailTone={signedClass(pnl.net_pnl_before_fx)}
            detail={chartNumber(pnl.net_pnl_before_fx_pct) === null ? 'Since inception' : `${signedPercent(pnl.net_pnl_before_fx_pct, locale)} all time`} />
          <Metric label="After FX P&L" value={signedValue(pnl.net_pnl)} detailTone={signedClass(pnl.net_pnl)}
            detail={chartNumber(summary.total_return_pct) === null ? 'Since inception' : `${signedPercent(summary.total_return_pct, locale)} all time`} />
        </dl>
      </section>
    </div>
    <div className="dashboard-positions">
      <section className="panel dashboard-holdings">
        <div className="panel-heading">
          <h2 className="panel-title">Top holdings</h2>
          <a href="#holdings" className="text-button">View holdings <ArrowRight size={14} /></a>
        </div>
        {top.length > 0 ? <div className="table-scroll">
          <table className="data-table holdings-overview-table">
            <thead><tr>
              <th>Asset</th><th className="overview-price">Market price</th><th>Market value</th>
              <th scope="col" title="Unrealized gain or loss at the purchase exchange rates, including buy fees">P&amp;L</th>
              <th scope="col" title="Unrealized gain or loss including currency movements and buy fees">After FX P&amp;L</th>
              <th className="overview-weight">Weight</th>
            </tr></thead>
            <tbody>{top.map((row) => <tr key={row.holding_key}>
              <td><a href={`#holdings?asset=${encodeURIComponent(row.holding_key)}`} className="asset-identity">
                <span className="asset-avatar">{row.ticker.slice(0, 2)}</span>
                <span><strong>{row.ticker}</strong><small>{row.name || row.exchange}</small></span>
              </a></td>
              <td className="overview-price">{money(row.price, row.currency, locale)}</td><td>{moneyValue(row.value)}</td>
              <HoldingPnl amount={row.unrealized_pnl_before_fx} rate={row.unrealized_return_before_fx_pct} currency={currency} locale={locale} />
              <HoldingPnl amount={row.unrealized} rate={row.base_return_pct} currency={currency} locale={locale} />
              <td className="overview-weight">{percent(row.weight, locale, 1)}</td>
            </tr>)}</tbody>
          </table>
        </div> : <div className="empty-holdings muted"><span>No open positions</span></div>}
      </section>
      <Allocation data={data} />
    </div>
    <section className="panel portfolio-breakdown">
      <div className="panel-heading">
        <div><h2 className="panel-title">Performance attribution</h2><p className="panel-subtitle">Price and FX gains before fees</p></div>
        {priorFxDate && <span className="pnl-freshness">Oldest FX observation {dateLabel(priorFxDate, settings)}</span>}
      </div>
      <dl>
        {([
          ['Asset P&L', pnl.asset_pnl, true], ['Currency P&L', pnl.currency_pnl, true],
          ['Net realized P&L', pnl.realized_pnl_before_fx, true, pnl.realized_pnl],
          ['Net unrealized P&L', pnl.unrealized_pnl_before_fx, true, pnl.unrealized_pnl],
          ['Net dividends', summary.dividends, false], ['Cash balance', summary.cash, false],
        ] as const).map(([label, amount, signed, afterFx]) => <div key={label}>
          <dt>{label}</dt><dd className={signed ? signedClass(amount) : ''}>{signed ? signedValue(amount) : moneyValue(amount)}</dd>
          {afterFx !== undefined && <dd className="attribution-after-fx">
            <small>After FX P&amp;L</small><span className={signedClass(afterFx)}>{signedValue(afterFx)}</span>
          </dd>}
        </div>)}
      </dl>
    </section>
    <Suspense fallback={<div className="panel empty-state" role="status">Loading P&amp;L charts…</div>}>
      <PnLCharts data={data} period={period} />
    </Suspense>
  </div>
}
