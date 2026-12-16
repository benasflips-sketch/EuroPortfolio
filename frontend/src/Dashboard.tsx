import { lazy, Suspense, useEffect, useId, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { ArrowRight, ChartNoAxesCombined, CircleAlert, FlaskConical, Plus } from 'lucide-react'
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { chartNumber, dateLabel, money, percent, signedClass, signedMoney, signedPercent } from './format'
import { historyTicks, PERIODS, selectHistory } from './history'
import type { Period } from './history'
import { api } from './api'
import { isoToday, LedgerDialog } from './LedgerDialog'
import { SegmentThumb } from './SegmentThumb'
import './ledger.css'
import { CURRENCIES } from './types'
import { ChangeNote } from './ChangeNote'
import type { Currency, DecimalValue, MarketSession, PageProps } from './types'
import { priceSeries, Sparkline } from './ui/Sparkline'
import { TickerIcon } from './ui/TickerIcon'

const PnLCharts = lazy(() => import('./PnLCharts'))

function Metric({ label, value, detail, detailTone = '', valueTone = '', action }: {
  label: string
  value: string
  detail: ReactNode
  detailTone?: string
  valueTone?: string
  action?: ReactNode
}) {
  return <div className="metric">
    <dt>{label}{action}</dt>
    <dd className={`metric-value ${valueTone}`}>{value}</dd>
    <dd className={`metric-note ${detailTone}`}>{detail}</dd>
  </div>
}

function CashDialog({ data, workspace, refresh, notify, onClose }: Pick<PageProps, 'data' | 'workspace' | 'refresh' | 'notify'> & {
  onClose: () => void
}) {
  const { base_currency: base, number_locale: locale } = data.settings
  const balances = new Map(data.summary.cash_breakdown.map(entry => [entry.currency, Number(entry.balance ?? 0)]))
  const [currency, setCurrency] = useState<Currency>(base as Currency)
  const current = balances.get(currency) ?? 0
  const [target, setTarget] = useState(String(Math.round(current * 100) / 100))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const parsed = Number(target.replace(',', '.'))
  const difference = Number.isFinite(parsed) && target.trim() !== '' ? Math.round((parsed - current) * 100) / 100 : null

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (difference === null) return setError('Enter the balance your broker shows for this currency.')
    if (difference === 0) return onClose()
    setBusy(true)
    setError('')
    try {
      await api('/transactions', workspace, {
        method: 'POST',
        body: JSON.stringify({
          date: isoToday(), type: difference > 0 ? 'deposit' : 'withdrawal', currency,
          amount: Math.abs(difference).toFixed(2), notes: 'Cash balance adjustment',
        }),
      })
      await refresh()
      notify(`${currency} cash set to ${money(parsed, currency, locale)}`)
      onClose()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The cash balance could not be updated.')
      setBusy(false)
    }
  }

  return <LedgerDialog title="Adjust cash balance" onClose={onClose} busy={busy}>
    <form className="ledger-dialog-form" onSubmit={submit}>
      <div className="ledger-dialog-body">
        <div className="ledger-fields">
          <label className="ledger-field">
            <span>Currency</span>
            <select value={currency} disabled={busy} onChange={event => {
              const next = event.target.value as Currency
              setCurrency(next)
              setTarget(String(Math.round((balances.get(next) ?? 0) * 100) / 100))
            }}>
              {CURRENCIES.map(code => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className="ledger-field">
            <span>Cash balance</span>
            <input inputMode="decimal" value={target} disabled={busy} autoFocus onChange={event => setTarget(event.target.value)} />
          </label>
        </div>
        <p className="ledger-help">
          Currently {money(current, currency, locale)}.
          {difference ? ` This records a ${difference > 0 ? 'deposit' : 'withdrawal'} of ${money(Math.abs(difference), currency, locale)} dated today, which you can undo.` : ''}
        </p>
        {error && <p className="ledger-error" role="alert">{error}</p>}
      </div>
      <div className="ledger-dialog-footer">
        <button className="button" type="button" disabled={busy} onClick={onClose}>Cancel</button>
        <button className="button primary" type="submit" disabled={busy || difference === null}>Save balance</button>
      </div>
    </form>
  </LedgerDialog>
}

/** The headline total; the decimal part is set quieter, like Wallet and Stocks. */
function BalanceValue({ value, currency, locale }: { value: DecimalValue; currency: string; locale: string }) {
  const numeric = chartNumber(value)
  if (numeric === null) return <p className="balance-value">{money(value, currency, locale)}</p>
  const parts = new Intl.NumberFormat(locale, { style: 'currency', currency }).formatToParts(numeric)
  const split = parts.findIndex(part => part.type === 'decimal')
  const whole = (split < 0 ? parts : parts.slice(0, split)).map(part => part.value).join('')
  const fraction = split < 0 ? '' : parts.slice(split).map(part => part.value).join('')
  return <p className="balance-value" aria-label={money(value, currency, locale)}>
    {whole}{fraction && <span className="balance-fraction">{fraction}</span>}
  </p>
}

function ChangeBadge({ amount, rate, label, currency, locale }: {
  amount: DecimalValue
  rate: DecimalValue
  label: string
  currency: string
  locale: string
}) {
  const tone = signedClass(amount)
  return <div className="balance-change">
    {rate !== null && <span className={`change-badge ${tone}`}>{signedPercent(rate, locale)}</span>}
    <strong className={tone}>{signedMoney(amount, currency, locale)}</strong>
    <span>{label}</span>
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
  const [scrubbed, setScrubbed] = useState<string | null>(null)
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
  // Scrubbing the chart drives the headline, like Stocks: value, date and change since the range start.
  const hovered = scrubbed ? chartData.find(point => point.date === scrubbed && point.chartValue !== null) : undefined
  const rangeStart = values[0]
  const hoverChange = hovered && rangeStart ? String((hovered.chartValue ?? 0) - (rangeStart.chartValue ?? 0)) : null
  const hoverRate = hovered && rangeStart?.chartValue ? String(((hovered.chartValue ?? 0) - rangeStart.chartValue) / rangeStart.chartValue) : null

  return <section className="dashboard-chart" aria-label="Portfolio value">
    <div className="panel-heading chart-heading">
      <div className="portfolio-balance">
        <h2 className="panel-title" aria-live="polite">{hovered ? dateLabel(hovered.date, data.settings) : 'Total portfolio value'}</h2>
        <BalanceValue value={hovered ? hovered.value : summary.value} currency={currency} locale={locale} />
        {hovered
          ? <ChangeBadge amount={hoverChange} rate={hoverRate} currency={currency} locale={locale}
            label={rangeStart ? `since ${dateLabel(rangeStart.date, data.settings)}` : ''} />
          : summary.daily_change === null
            ? <div className="balance-change"><span>Daily change</span><span>Previous valuation required</span></div>
            : <ChangeBadge amount={summary.daily_change} rate={summary.daily_change_pct} label="today" currency={currency} locale={locale} />}
        <p className="balance-composition">{hovered
          ? `Net contributions ${money(hovered.net_contributions, currency, locale)}`
          : 'Holdings + cash'}</p>
      </div>
      <div className="period-control" role="group" aria-label="Portfolio chart time range" title="Applies to portfolio value and historical P&L">
        <SegmentThumb />
        {PERIODS.map((item) => <button key={item} type="button" aria-pressed={period === item} onClick={() => setPeriod(item)}>{item}</button>)}
      </div>
    </div>
    {values.length > 0
      ? <div className="value-plot" role="figure" aria-label={`Portfolio valuation for ${period}`}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ left: 0, right: 22, top: 16, bottom: 4 }}
            onMouseMove={(state) => setScrubbed(state?.activeLabel == null ? null : String(state.activeLabel))}
            onMouseLeave={() => setScrubbed(null)}>
            <defs>
              <linearGradient id={fillId} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-line)" stopOpacity={0.13} />
                <stop offset="100%" stopColor="var(--chart-line)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <YAxis width={67} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={(value: number) => axisMoney.format(value)} tickMargin={11} domain={['auto', 'auto']} />
            <XAxis dataKey="date" ticks={historyTicks(chartData, period)} tickLine={false} axisLine={false} tickMargin={12} minTickGap={18}
              interval="preserveStartEnd" tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={(value: string) => shortDate.format(new Date(`${value}T00:00:00Z`))} />
            <Tooltip isAnimationActive={false} cursor={{ stroke: 'var(--faint)', strokeWidth: 1 }} content={() => null} />
            <Area type="linear" dataKey="chartValue" stroke="var(--chart-line)" strokeWidth={2}
              fill={`url(#${fillId})`} fillOpacity={1} connectNulls={false} isAnimationActive={false}
              dot={values.length === 1 ? { r: 4, fill: 'var(--chart-line)' } : false}
              activeDot={{ r: 4, fill: 'var(--chart-line)', stroke: 'var(--panel)', strokeWidth: 2 }} />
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
        <SegmentThumb />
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

function countdown(target: string | null, now: number) {
  if (!target) return ''
  const minutes = Math.max(0, Math.round((Date.parse(target) - now) / 60000))
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  const rest = minutes % 60
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${rest}m` : `${rest}m`
}

function Markets({ sessions }: { sessions: MarketSession[] }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  return <section className="panel markets-panel">
    <div className="panel-heading">
      <h2 className="panel-title">Markets</h2>
      <span className="panel-subtitle">{sessions.filter(item => item.open).length} of {sessions.length} open</span>
    </div>
    <ul className="markets-list">
      {sessions.map(session => {
        const progress = session.open && session.opens_at && session.closes_at
          ? Math.min(1, Math.max(0, (now - Date.parse(session.opens_at)) / (Date.parse(session.closes_at) - Date.parse(session.opens_at))))
          : 0
        return <li key={session.mic}>
          <i className={`market-dot ${session.open ? 'open' : ''}`} aria-hidden />
          <span className="market-name"><strong>{session.name}</strong><small>{session.city}</small></span>
          <span className="market-time">
            <strong>{session.open ? 'Open' : 'Closed'}</strong>
            <small>{session.open ? `closes in ${countdown(session.closes_at, now)}` : session.opens_at ? `opens in ${countdown(session.opens_at, now)}` : ''}</small>
          </span>
          <span className="market-track" aria-hidden><span style={{ width: `${progress * 100}%` }} /></span>
        </li>
      })}
    </ul>
    <p className="markets-note">Regular sessions; public holidays are not shown.</p>
  </section>
}

export function Dashboard(props: PageProps) {
  const [period, setPeriod] = useState<Period>('6M')
  const [adjustingCash, setAdjustingCash] = useState(false)
  const [funding, setFunding] = useState(false)
  const { data, workspace, setWorkspace, refresh, notify } = props
  const { summary, settings, holdings, pnl } = data
  const { base_currency: currency, number_locale: locale } = settings
  const sparkStart = (() => {
    const date = new Date(`${summary.as_of}T00:00:00Z`)
    date.setUTCDate(date.getUTCDate() - 30)
    return date.toISOString().slice(0, 10)
  })()
  const top = [...holdings].sort((a, b) => (chartNumber(b.value) ?? -Infinity) - (chartNumber(a.value) ?? -Infinity)).slice(0, 5)
  const hasMissingMarketPrice = holdings.some(holding => holding.price === null)
  const signedValue = (value: DecimalValue) => signedMoney(value, currency, locale)
  const moneyValue = (value: DecimalValue) => money(value, currency, locale)
  const openPositions = holdings.filter(holding => Number(holding.quantity) !== 0).length
  const holdingsValue = holdings.some(holding => holding.value === null) ? null
    : holdings.reduce((sum, holding) => sum + Number(holding.value), 0)
  const cashNegative = (chartNumber(summary.cash) ?? 0) < -0.005
  const cashDetail = summary.cash_breakdown
    .filter(entry => Number(entry.balance ?? 0) !== 0)
    .map(entry => `${entry.currency} ${money(entry.balance, entry.currency, locale)}`)
    .join(' · ')

  async function fundPurchases() {
    setFunding(true)
    try {
      const { updated } = await api<{ updated: number }>('/transactions/fund-purchases', workspace, { method: 'POST' })
      await refresh()
      notify(updated ? `${updated} ${updated === 1 ? 'purchase now counts' : 'purchases now count'} as new money` : 'Cash already covers every purchase')
    } catch (reason) {
      notify(reason instanceof Error ? reason.message : 'Purchases could not be updated.')
    } finally {
      setFunding(false)
    }
  }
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
          <Metric label="Holdings" value={money(holdingsValue, currency, locale)}
            detail={`${openPositions} position${openPositions === 1 ? '' : 's'} · market value`} />
          <Metric label="Cash" value={moneyValue(summary.cash)} valueTone={cashNegative ? 'negative' : ''}
            action={<button className="text-button metric-action" type="button" onClick={() => setAdjustingCash(true)}>Adjust</button>}
            detail={cashNegative
              ? <>Purchases were paid from cash you never deposited. <button className="text-button metric-action" type="button" disabled={funding} onClick={fundPurchases}>Fix it</button></>
              : cashDetail || 'No cash held'} />
          <Metric label="Total P&L" value={signedValue(pnl.net_pnl_before_fx)}
            detail={<ChangeNote rate={pnl.net_pnl_before_fx_pct} locale={locale}>at purchase exchange rates</ChangeNote>} />
          <Metric label="After FX P&L" value={signedValue(pnl.net_pnl)}
            detail={chartNumber(summary.total_return_pct) === null
              ? 'Including currency moves'
              : <ChangeNote rate={summary.total_return_pct} locale={locale}>on {moneyValue(summary.net_contributions)} invested</ChangeNote>} />
        </dl>
      </section>
    </div>
    {adjustingCash && <CashDialog data={data} workspace={workspace} refresh={refresh} notify={notify} onClose={() => setAdjustingCash(false)} />}
    <div className="dashboard-positions">
      <section className="panel dashboard-holdings">
        <div className="panel-heading">
          <h2 className="panel-title">Top holdings</h2>
          <a href="#holdings" className="text-button">View holdings <ArrowRight size={14} /></a>
        </div>
        {top.length > 0 ? <div className="table-scroll">
          <table className="data-table holdings-overview-table">
            <thead><tr>
              <th>Asset</th><th className="overview-spark" aria-label="30-day price trend" /><th className="overview-price">Market price</th>
              <th title="Price move since the previous close, in your currency">Today</th><th>Market value</th>
              <th scope="col" title="Unrealized gain or loss at the purchase exchange rates, including buy fees">P&amp;L</th>
              <th scope="col" title="Unrealized gain or loss including currency movements and buy fees">After FX P&amp;L</th>
              <th className="overview-weight">Weight</th>
            </tr></thead>
            <tbody>{top.map((row) => <tr key={row.holding_key} className="clickable-row"
              onClick={(event) => { if (!(event.target as HTMLElement).closest('a')) window.location.hash = `holdings?asset=${encodeURIComponent(row.holding_key)}` }}>
              <td><a href={`#holdings?asset=${encodeURIComponent(row.holding_key)}`} className="asset-identity">
                <TickerIcon ticker={row.ticker || row.isin} holdingKey={row.holding_key} colors={settings.asset_colors} />
                <span><strong>{row.ticker}</strong><small>{row.name || row.exchange}</small></span>
              </a></td>
              <td className="overview-spark"><Sparkline values={priceSeries(data.prices, row.ticker, row.exchange, row.currency, sparkStart)} /></td>
              <td className="overview-price">{money(row.price, row.currency, locale)}</td>
              <td className={signedClass(row.day_change ?? null)}>{row.day_change_pct == null ? '—' : signedPercent(row.day_change_pct, locale)}</td>
              <td>{moneyValue(row.value)}</td>
              <HoldingPnl amount={row.unrealized_pnl_before_fx} rate={row.unrealized_return_before_fx_pct} currency={currency} locale={locale} />
              <HoldingPnl amount={row.unrealized} rate={row.base_return_pct} currency={currency} locale={locale} />
              <td className="overview-weight">{percent(row.weight, locale, 1)}</td>
            </tr>)}</tbody>
          </table>
        </div> : <div className="empty-holdings muted"><span>No open positions</span></div>}
      </section>
      <div className="dashboard-side">
        <Allocation data={data} />
        {data.markets && data.markets.length > 0 && <Markets sessions={data.markets} />}
      </div>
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
