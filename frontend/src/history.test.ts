import { describe, expect, it } from 'vitest'
import { historyTicks, periodStart, selectHistory } from './history'
import { chartNumber, dateLabel, money, percent, signedClass } from './format'

describe('portfolio history ranges', () => {
  it('clamps month offsets at the end of the month', () => {
    expect(periodStart('2024-03-31', '1M')).toBe('2024-02-29')
    expect(periodStart('2024-02-29', '1Y')).toBe('2023-02-28')
  })

  it('keeps valuation gaps within a range and includes both dates for a 1D comparison', () => {
    const rows = [
      { date: '2024-12-30', value: '160' },
      { date: '2024-12-31', value: null },
      { date: '2025-01-01', value: '200' },
      { date: '2025-01-02', value: '250' },
    ]
    expect(selectHistory(rows, '2025-01-01', '1D')).toEqual(rows.slice(1, 3))
    expect(selectHistory(rows, '2025-01-01', 'YTD')).toEqual(rows.slice(2, 3))
    expect(selectHistory(rows, '2025-01-01', 'ALL')).toEqual(rows.slice(0, 3))
  })

  it('shows each month only once on a six-month chart', () => {
    const dates = ['2025-01-03', '2025-01-29', '2025-02-01', '2025-02-18', '2025-03-01']
    expect(historyTicks(dates.map((date) => ({ date })), '6M')).toEqual([dates[0], dates[2], dates[4]])
  })
})

describe('financial display', () => {
  it('distinguishes missing metrics, zero, and signed returns', () => {
    expect(money(null, 'EUR')).toBe('—')
    expect(money('0', 'EUR')).toBe('€0.00')
    expect(percent('0.1')).toBe('10.00%')
    expect(chartNumber('')).toBeNull()
    expect(signedClass('-0.01')).toBe('negative')
  })

  it('honors base currency precision and the ISO date setting', () => {
    expect(money('120.42', 'JPY')).toContain('120')
    expect(money('120.42', 'JPY')).not.toContain('42')
    expect(dateLabel('2025-01-01', { number_locale: 'de-DE', date_format: 'iso' })).toBe('2025-01-01')
  })
})
