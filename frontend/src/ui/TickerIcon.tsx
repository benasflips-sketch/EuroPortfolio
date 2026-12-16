import type { CSSProperties } from 'react'

/** Signature colours for common listings; anything else gets a stable colour from its ticker. */
const BRAND: Record<string, string> = {
  VWCE: '#96151d', VUSA: '#96151d', VWRL: '#96151d', NVDA: '#76b900', MSFT: '#0078d4', ASML: '#10069f',
  SAP: '#0070f2', AAPL: '#3a3a3c', 'NOVO B': '#001965', NOVO: '#001965', AMZN: '#ff9900', GOOGL: '#4285f4',
  GOOG: '#4285f4', META: '#0866ff', TSLA: '#cc0000', NFLX: '#e50914', AMD: '#1d1d1f', INTC: '#0068b5',
  EUNL: '#1d1d1f', IWDA: '#1d1d1f', SXR8: '#1d1d1f', CSPX: '#1d1d1f', MC: '#3a3a3c', OR: '#1d1d1f',
  SIE: '#009999', ALV: '#003781', AIR: '#00205b', NESN: '#7b8a8b', ROG: '#0b41cd', SHEL: '#dd1d21',
  AZN: '#830051', ULVR: '#1f36c7', BRK: '#3a3a3c', 'BRK.B': '#3a3a3c', JPM: '#5a4a42', V: '#1a1f71',
  MA: '#eb001b', KO: '#f40009', PEP: '#004b93', ADYEN: '#0abf53', RMS: '#f37021', TTE: '#ed0000',
}

const AUTO = ['#2f6fdf', '#7a4fd6', '#c2410c', '#0f8a6a', '#b4235a', '#0e7490', '#8a5a00', '#4d5bd1', '#9b3fb5', '#1f7a3a']

function hash(text: string) {
  let value = 2166136261
  for (const char of text) value = Math.imul(value ^ char.charCodeAt(0), 16777619)
  return Math.abs(value)
}

export function autoColor(ticker: string) {
  return BRAND[ticker.toUpperCase()] ?? AUTO[hash(ticker.toUpperCase()) % AUTO.length]
}

export function tickerColor(ticker: string, key: string, colors?: Record<string, string>) {
  return colors?.[key] ?? autoColor(ticker)
}

/** Relative luminance below this reads as "black" on a dark card, so those icons get an outline. */
function isDark(hex: string) {
  const [r, g, b] = [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16) / 255)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.16
}

export function TickerIcon({ ticker, holdingKey, colors, size = 32 }: {
  ticker: string
  holdingKey: string
  colors?: Record<string, string>
  size?: number
}) {
  const color = tickerColor(ticker, holdingKey, colors)
  const letters = ticker.replace(/[^A-Za-z0-9]/g, '').slice(0, ticker.length > 4 ? 2 : 4).toUpperCase() || '?'
  const style = { '--tk': color, width: size, height: size, fontSize: letters.length > 3 ? size * .28 : size * .34 } as CSSProperties
  return <span className={`tk${isDark(color) ? ' dark' : ''}`} style={style} aria-hidden>{letters}</span>
}
