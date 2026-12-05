export const CURRENCIES = ['EUR', 'USD', 'GBP', 'CHF', 'JPY', 'SEK', 'NOK', 'CAD', 'AUD'] as const
export type Currency = (typeof CURRENCIES)[number]
export type Workspace = 'real' | 'demo'
export type DecimalValue = string | null
export type TransactionType = 'buy' | 'sell' | 'dividend' | 'deposit' | 'withdrawal' | 'fee' | 'split'

export interface Transaction {
  id: string
  date: string
  type: TransactionType
  name: string
  ticker: string
  isin: string
  exchange: string
  asset_type: string
  sector: string
  country: string
  currency: Currency
  quantity: DecimalValue
  price: DecimalValue
  amount: DecimalValue
  fee: DecimalValue
  tax: DecimalValue
  fx_rate: DecimalValue
  total_value: DecimalValue
  broker: string
  notes: string
  status: 'confirmed' | 'estimated'
}

export interface Price {
  ticker: string
  exchange: string
  date: string
  currency: Currency
  price: string
  source: string
}

export interface Rate {
  date: string
  currency: Currency
  rate: string
  source: string
}

export interface SettingsData {
  base_currency: Currency
  cost_basis: 'fifo' | 'average'
  benchmark_ticker: string
  benchmark_exchange: string
  theme: 'dark' | 'light' | 'system'
  number_locale: string
  date_format: 'locale' | 'iso'
  provider: 'manual' | 'ecb'
}

export interface Holding {
  holding_key: string
  ticker: string
  name: string
  isin: string
  exchange: string
  asset_type: string
  sector: string
  country: string
  currency: Currency
  quantity: string
  average_price: DecimalValue
  average_cost: DecimalValue
  cost_basis: DecimalValue
  price: DecimalValue
  price_date: string | null
  price_stale: boolean
  price_source: string | null
  fx_date: string | null
  value: DecimalValue
  realized: DecimalValue
  unrealized: DecimalValue
  total_return: DecimalValue
  total_return_pct: DecimalValue
  weight: DecimalValue
  asset_effect: DecimalValue
  fx_effect: DecimalValue
}

export interface HistoryPoint {
  date: string
  value: DecimalValue
  net_contributions: DecimalValue
  realized: DecimalValue
  unrealized: DecimalValue
  drawdown: DecimalValue
  benchmark: DecimalValue
  benchmark_portfolio: DecimalValue
  performance: DecimalValue
}

export interface AllocationItem {
  name: string
  value: DecimalValue
  weight: DecimalValue
}

export interface DividendEntry {
  id: string
  date: string
  ticker: string
  name: string
  currency: Currency
  status: 'confirmed' | 'estimated'
  gross: string
  tax: string
  fee: string
  net: string
  fx_rate: DecimalValue
  gross_base: DecimalValue
  tax_base: DecimalValue
  fee_base: DecimalValue
  net_base: DecimalValue
}

export interface DividendGroup {
  name: string
  gross: DecimalValue
  tax: DecimalValue
  fee: DecimalValue
  net: DecimalValue
}

export interface Portfolio {
  settings: SettingsData
  transactions: Transaction[]
  prices: Price[]
  rates: Rate[]
  can_undo: boolean
  can_redo: boolean
  summary: {
    value: DecimalValue
    net_contributions: DecimalValue
    total_return: DecimalValue
    total_return_pct: DecimalValue
    daily_change: DecimalValue
    daily_change_pct: DecimalValue
    realized: DecimalValue
    unrealized: DecimalValue
    dividends: DecimalValue
    cash: DecimalValue
    fx_effect: DecimalValue
    asset_effect: DecimalValue
    twr: DecimalValue
    xirr: DecimalValue
    fees: DecimalValue
    as_of: string
    missing: string[]
  }
  holdings: Holding[]
  asset_performance: Holding[]
  history: HistoryPoint[]
  benchmark_start: string | null
  allocation: Record<'asset' | 'sector' | 'country' | 'currency', AllocationItem[]>
  dividends: {
    entries: DividendEntry[]
    gross: DecimalValue
    tax: DecimalValue
    fee: DecimalValue
    net: DecimalValue
    monthly: DividendGroup[]
    yearly: DividendGroup[]
    by_asset: DividendGroup[]
  }
  contributions: { month: string; amount: DecimalValue }[]
}

export interface PageProps {
  data: Portfolio
  workspace: Workspace
  refresh: () => Promise<void>
  setWorkspace: (workspace: Workspace) => void
  notify: (message: string) => void
}
