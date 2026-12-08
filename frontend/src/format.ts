import type { SettingsData } from './types'

export const CHART_COLORS = ['var(--chart-primary)', 'var(--pnl-fx)', '#548d80', '#b08b65', '#8e9db5', '#648895', '#b985a0']

type FormatValue = string | number | null | undefined

function format(value: FormatValue, locale: string, options: Intl.NumberFormatOptions) {
  if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return '—'
  return new Intl.NumberFormat(locale, options).format(value as number)
}

export function money(value: FormatValue, currency: string, locale = 'en-IE', digits?: number) {
  return format(value, locale, {
    style: 'currency', currency, currencyDisplay: currency === 'GBX' ? 'code' : undefined,
    maximumFractionDigits: digits, minimumFractionDigits: digits,
  })
}

export function number(value: FormatValue, locale = 'en-IE', digits = 4) {
  return format(value, locale, { maximumFractionDigits: digits })
}

export function percent(value: FormatValue, locale = 'en-IE', digits = 2) {
  return format(value, locale, { style: 'percent', maximumFractionDigits: digits, minimumFractionDigits: digits })
}

export function signedClass(value: FormatValue) {
  const numeric = chartNumber(value)
  if (numeric === null || numeric === 0) return 'muted'
  return numeric > 0 ? 'positive' : 'negative'
}

export function signedMoney(value: FormatValue, currency: string, locale = 'en-IE', digits?: number) {
  return format(value, locale, {
    style: 'currency', currency, currencyDisplay: currency === 'GBX' ? 'code' : undefined,
    signDisplay: 'exceptZero', maximumFractionDigits: digits, minimumFractionDigits: digits,
  })
}

export function signedPercent(value: FormatValue, locale = 'en-IE', digits = 2) {
  return format(value, locale, {
    style: 'percent', signDisplay: 'exceptZero', maximumFractionDigits: digits, minimumFractionDigits: digits,
  })
}

export function chartNumber(value: FormatValue): number | null {
  if (value === null || value === undefined || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

export function dateLabel(value: string | null | undefined, settings: Pick<SettingsData, 'number_locale' | 'date_format'>) {
  if (!value) return '—'
  if (settings.date_format === 'iso') return value
  return new Intl.DateTimeFormat(settings.number_locale, {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  }).format(new Date(`${value}T00:00:00Z`))
}
