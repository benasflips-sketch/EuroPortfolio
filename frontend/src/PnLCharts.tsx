import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import { chartNumber, dateLabel, signedClass, signedMoney } from './format'
import { historyTicks, selectHistory } from './history'
import type { Period } from './history'
import { pnlWaterfall } from './pnl'
import type { Portfolio } from './types'

function axisCurrency(currency: string, locale: string) {
  const formatter = new Intl.NumberFormat(locale, {
    notation: 'compact', style: 'currency', currency, maximumFractionDigits: 1,
  })
  return (value: number) => formatter.format(value)
}

function PnLHistory({ data, period }: { data: Portfolio; period: Period }) {
  const { base_currency: currency, number_locale: locale } = data.settings
  const points = selectHistory(data.history, data.summary.as_of, period).map((point) => ({
    ...point, asset: chartNumber(point.asset_pnl), exchange: chartNumber(point.currency_pnl),
  }))
  const counts = {
    asset: points.filter((point) => point.asset !== null).length,
    exchange: points.filter((point) => point.exchange !== null).length,
  }
  const hasData = counts.asset > 0 || counts.exchange > 0
  const hasGaps = counts.asset < points.length || counts.exchange < points.length
  const shortDate = new Intl.DateTimeFormat(locale, {
    month: 'short',
    day: period === '1D' || period === '1W' || period === '1M' ? 'numeric' : undefined,
    year: period === 'ALL' && points[0]?.date.slice(0, 4) !== data.summary.as_of.slice(0, 4) ? '2-digit' : undefined,
    timeZone: 'UTC',
  })

  return <section className="panel pnl-chart">
    <div className="panel-heading">
      <div><h3 className="panel-title">Asset and currency P&amp;L</h3><p className="panel-subtitle">Cumulative gains in {currency}</p></div>
      <span className="pnl-period">{period}</span>
    </div>
    {!hasData ? <p className="empty-state">No price and FX attribution is available for this range.</p>
      : <div className="pnl-plot" role="figure" aria-label={`Historical asset and currency P&L for ${period}`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ left: 0, right: 18, top: 10, bottom: 1 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <YAxis width={65} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={axisCurrency(currency, locale)} tickMargin={7} domain={['auto', 'auto']} />
            <XAxis dataKey="date" ticks={historyTicks(points, period)} tickLine={false} axisLine={false} tickMargin={8}
              minTickGap={18} interval="preserveStartEnd" tick={{ fill: 'var(--muted)', fontSize: 11 }}
              tickFormatter={(value: string) => shortDate.format(new Date(`${value}T00:00:00Z`))} />
            <ReferenceLine y={0} stroke="var(--border-strong)" />
            <Tooltip isAnimationActive={false} cursor={{ stroke: 'var(--chart-secondary)', strokeDasharray: '3 3' }}
              content={({ active, label }) => {
                const row = active && points.find((point) => point.date === label)
                if (!row) return null
                return <div className="chart-tooltip">
                  <strong>{dateLabel(row.date, data.settings)}</strong>
                  <div><i className="legend-line valuation-line" />Asset prices <b>{signedMoney(row.asset_pnl, currency, locale)}</b></div>
                  <div><i className="legend-line pnl-fx-line" />Currency <b>{signedMoney(row.currency_pnl, currency, locale)}</b></div>
                </div>
              }} />
            <Line type="linear" dataKey="asset" stroke="var(--chart-primary)" strokeWidth={2}
              connectNulls={false} dot={counts.asset === 1} isAnimationActive={false} />
            <Line type="linear" dataKey="exchange" stroke="var(--pnl-fx)" strokeWidth={1.7} strokeDasharray="5 3"
              connectNulls={false} dot={counts.exchange === 1} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>}
    <div className="chart-footer">
      <span><i className="legend-line valuation-line" /> Asset prices</span>
      <span><i className="legend-line pnl-fx-line" /> Currency, including cash</span>
      {hasData && hasGaps && <span className="chart-gap-note">Gaps indicate missing data</span>}
    </div>
  </section>
}

function PnLWaterfall({ data }: { data: Portfolio }) {
  const { base_currency: currency, number_locale: locale } = data.settings
  const steps = pnlWaterfall(data.pnl)
  const hasTransactions = data.transactions.some((transaction) => transaction.status === 'confirmed')
  return <section className="panel pnl-chart">
    <div className="panel-heading">
      <div><h3 className="panel-title">P&amp;L waterfall</h3><p className="panel-subtitle">Price gains, dividends, fees and currency movements</p></div>
    </div>
    {!hasTransactions ? <p className="empty-state">The breakdown appears after you record a transaction.</p>
      : !steps.length ? <p className="empty-state">A complete breakdown requires prices and FX rates for each component.</p>
      : <>
        <div className="pnl-plot pnl-waterfall" role="figure" aria-label="Portfolio Net P&L and After FX P&L waterfall">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={steps} layout="vertical" margin={{ left: 0, right: 19, top: 6, bottom: 1 }}>
              <CartesianGrid horizontal={false} stroke="var(--border)" />
              <XAxis type="number" tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }}
                tickFormatter={axisCurrency(currency, locale)} tickMargin={7} domain={['auto', 'auto']} />
              <YAxis dataKey="label" type="category" width={95} tickMargin={8} tickLine={false} axisLine={false}
                tick={{ fill: 'var(--muted)', fontSize: 11 }} />
              <ReferenceLine x={0} stroke="var(--border-strong)" />
              <Tooltip cursor={{ fill: 'var(--surface)' }} isAnimationActive={false}
                content={({ active, label }) => {
                  const step = active && steps.find((row) => row.label === label)
                  if (!step) return null
                  return <div className="chart-tooltip"><strong>{step.detail}</strong><div>{signedMoney(step.amount, currency, locale)}</div></div>
                }} />
              <Bar dataKey="bounds" maxBarSize={18} radius={2} isAnimationActive={false}>
                {steps.map((step) => <Cell key={step.id} fill={step.id === 'after_fx' ? 'var(--control-solid)'
                  : step.total ? 'var(--pnl-fx)'
                    : step.change < 0 ? 'var(--pnl-bar-negative)' : 'var(--chart-primary)'} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <dl className="pnl-waterfall-values">
          {steps.map((step) => <div key={step.id}><dt>{step.label}</dt>
            <dd className={signedClass(step.amount)}>{signedMoney(step.amount, currency, locale)}</dd></div>)}
        </dl>
      </>}
  </section>
}

export default function PnLCharts({ data, period }: { data: Portfolio; period: Period }) {
  return <div className="pnl-charts">
    <PnLHistory data={data} period={period} />
    <PnLWaterfall data={data} />
  </div>
}
