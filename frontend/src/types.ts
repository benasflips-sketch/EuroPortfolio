export const CURRENCIES = ['EUR', 'USD', 'GBP', 'CHF', 'JPY', 'SEK', 'NOK', 'CAD', 'AUD'] as const
export type Currency = (typeof CURRENCIES)[number]
export const QUOTE_CURRENCIES = [...CURRENCIES, 'GBX'] as const
export type QuoteCurrency = (typeof QUOTE_CURRENCIES)[number]
export type Workspace = 'real' | 'demo'
export type DecimalValue = string | null
export type ExecutionFxSource = 'execution' | 'manual' | 'ecb' | 'twelvedata' | 'demo' | 'identity'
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
  currency: QuoteCurrency
  quantity: DecimalValue
  price: DecimalValue
  amount: DecimalValue
  fee: DecimalValue
  tax: DecimalValue
  fx_rate: DecimalValue
  fx_date?: string | null
  fx_source?: ExecutionFxSource | null
  total_value: DecimalValue
  broker: string
  notes: string
  status: 'confirmed' | 'estimated'
  /** Buy paid with new money, or sell proceeds withdrawn: the cash balance does not move. */
  external_cash: boolean
}

export interface Price {
  ticker: string
  exchange: string
  date: string
  currency: QuoteCurrency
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
  stream_market_data?: boolean
  auto_refresh?: boolean
  reduce_motion?: boolean
  asset_colors?: Record<string, string>
}

export interface AcquisitionLot {
  id: string
  date: string
  quantity: string
  currency: QuoteCurrency
  purchase_price: DecimalValue
  gross_cost: DecimalValue
  acquisition_fx_rate: DecimalValue
  acquisition_fx_date: string | null
  acquisition_fx_source: string | null
  current_price: DecimalValue
  current_fx_rate: DecimalValue
  current_fx_date: string | null
  current_fx_source: string | null
  current_fx_stale: boolean
  value: DecimalValue
  local_return_pct: DecimalValue
  asset_pnl: DecimalValue
  currency_pnl: DecimalValue
  gross_pnl: DecimalValue
  fees: DecimalValue
  net_pnl: DecimalValue
  net_pnl_before_fx: DecimalValue
  gross_return_pct: DecimalValue
  base_return_pct: DecimalValue
  base_return_before_fx_pct: DecimalValue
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
  currency: QuoteCurrency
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
  gross_cost: DecimalValue
  acquisition_fx_rate: DecimalValue
  current_fx_rate: DecimalValue
  current_fx_date: string | null
  current_fx_source: string | null
  current_fx_stale: boolean
  local_return_pct: DecimalValue
  asset_pnl: DecimalValue
  currency_pnl: DecimalValue
  gross_pnl: DecimalValue
  fees: DecimalValue
  net_pnl: DecimalValue
  net_pnl_before_fx: DecimalValue
  gross_return_pct: DecimalValue
  base_return_pct: DecimalValue
  realized_asset_pnl: DecimalValue
  realized_currency_pnl: DecimalValue
  realized_pnl_before_fx: DecimalValue
  unrealized_asset_pnl: DecimalValue
  unrealized_currency_pnl: DecimalValue
  unrealized_pnl_before_fx: DecimalValue
  unrealized_return_before_fx_pct: DecimalValue
  previous_price?: DecimalValue
  day_change?: DecimalValue
  day_change_pct?: DecimalValue
  lots: AcquisitionLot[]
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
  asset_pnl: DecimalValue
  currency_pnl: DecimalValue
  benchmarks?: Record<string, DecimalValue>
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
  currency: QuoteCurrency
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

export interface PortfolioPnL {
  asset_pnl: DecimalValue
  currency_pnl: DecimalValue
  cash_fx_pnl: DecimalValue
  realized_pnl: DecimalValue
  realized_pnl_before_fx: DecimalValue
  unrealized_pnl: DecimalValue
  unrealized_pnl_before_fx: DecimalValue
  gross_pnl: DecimalValue
  fees: DecimalValue
  dividends: DecimalValue
  net_pnl: DecimalValue
  net_pnl_before_fx: DecimalValue
  net_pnl_before_fx_pct: DecimalValue
}

export interface MarketStreamStatus {
  state: 'off' | 'connecting' | 'waiting' | 'live' | 'fallback'
  last_tick: number | null
  issue: string | null
  version: number
}

export interface MarketDataStatus {
  connected: boolean
  checked_at: string | null
  prices: number
  rates: number
  remaining: number
  issues: string[]
  interval_s: number | null
  credits_used: number
  daily_credits: number
  stream?: MarketStreamStatus
}

export interface Portfolio {
  settings: SettingsData
  transactions: Transaction[]
  prices: Price[]
  rates: Rate[]
  market_data: MarketDataStatus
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
    cash_breakdown: {
      currency: Currency
      balance: DecimalValue
      value: DecimalValue
      fx_date: string | null
      fx_stale: boolean
      fx_source: string | null
    }[]
    fx_effect: DecimalValue
    asset_effect: DecimalValue
    twr: DecimalValue
    xirr: DecimalValue
    fees: DecimalValue
    as_of: string
    missing: string[]
  }
  holdings: Holding[]
  pnl: PortfolioPnL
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
  benchmarks?: BenchmarkInfo[]
  markets?: MarketSession[]
  dividend_forecast?: DividendForecast
}

export interface BenchmarkInfo {
  id: string
  name: string
  ticker: string
  exchange: string
}

export interface MarketSession {
  mic: string
  name: string
  city: string
  open: boolean
  opens_at: string | null
  closes_at: string | null
  progress: number | null
}

export interface UpcomingDividend {
  ticker: string
  exchange: string
  name: string
  ex_date: string
  per_share: DecimalValue
  currency: QuoteCurrency
  quantity: DecimalValue
  amount: DecimalValue
  estimated: boolean
}

export interface DividendForecast {
  status: 'available' | 'unavailable' | 'disconnected' | 'pending'
  upcoming: UpcomingDividend[]
  monthly: { month: string; amount: DecimalValue }[]
  annual: DecimalValue
  yield: DecimalValue
  next: UpcomingDividend | null
}

export interface PageProps {
  data: Portfolio
  workspace: Workspace
  refresh: () => Promise<void>
  setWorkspace: (workspace: Workspace) => void
  notify: (message: string, action?: NoticeAction) => void
}

export interface NoticeAction {
  label: string
  run: () => void | Promise<void>
}

export interface ListingMatch {
  ticker: string
  exchange: string
  currency: QuoteCurrency
  name: string
  venue: string
  asset_type: string
  country: string
}
