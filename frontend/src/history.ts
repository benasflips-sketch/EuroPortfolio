export const PERIODS = ['1D', '1W', '1M', '3M', '6M', 'YTD', '1Y', 'ALL'] as const
export type Period = (typeof PERIODS)[number]

export function periodStart(asOf: string, period: Period): string | null {
  if (period === 'ALL') return null
  const date = new Date(`${asOf}T00:00:00Z`)
  if (period === 'YTD') {
    date.setUTCMonth(0, 1)
  } else if (period === '1D' || period === '1W') {
    date.setUTCDate(date.getUTCDate() - (period === '1D' ? 1 : 7))
  } else {
    const day = date.getUTCDate()
    const months = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12 }
    date.setUTCMonth(date.getUTCMonth() - months[period], 1)
    const lastDay = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate()
    date.setUTCDate(Math.min(day, lastDay))
  }
  return date.toISOString().slice(0, 10)
}

export function selectHistory<T extends { date: string }>(history: T[], asOf: string, period: Period) {
  const start = periodStart(asOf, period)
  return history.filter(({ date }) => date <= asOf && (start === null || date >= start))
}

export function historyTicks(history: { date: string }[], period: Period): string[] {
  if (period === '1D' || period === '1W') return history.map(({ date }) => date)
  if (period === '1M') return history.filter((_, index) => index % 7 === 0).map(({ date }) => date)

  const firstInMonth = history.filter(({ date }, index) => date.slice(0, 7) !== history[index - 1]?.date.slice(0, 7))
  const step = Math.max(1, Math.ceil(firstInMonth.length / 7))
  return firstInMonth.filter((_, index) => index % step === 0).map(({ date }) => date)
}
