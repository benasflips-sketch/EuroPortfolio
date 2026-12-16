export function Sparkline({ values, width = 72, height = 26, tone }: {
  values: number[]
  width?: number
  height?: number
  tone?: 'positive' | 'negative'
}) {
  if (values.length < 2) return <svg className="spark" width={width} height={height} aria-hidden />
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const points = values.map((value, index) => `${(index / (values.length - 1)) * width},${height - 2 - ((value - min) / span) * (height - 4)}`)
  const direction = tone ?? (values[values.length - 1] >= values[0] ? 'positive' : 'negative')
  return <svg className={`spark ${direction}`} width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden>
    <polyline points={points.join(' ')} fill="none" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
  </svg>
}

/** Closing prices of one listing, oldest first, from the stored price table. */
export function priceSeries(prices: { ticker: string; exchange: string; date: string; price: string; currency: string }[],
  ticker: string, exchange: string, currency: string, since?: string) {
  return prices
    .filter(row => row.ticker === ticker && row.exchange === exchange && row.currency === currency && (!since || row.date >= since))
    .sort((a, b) => a.date.localeCompare(b.date))
    .map(row => Number(row.price))
    .filter(Number.isFinite)
}
