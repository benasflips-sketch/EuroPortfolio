import { ChartCandlestick, CircleAlert, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ComponentType, FormEvent } from 'react'
import type { PageProps } from './types'
import './tradingview.css'

const scriptUrl = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js'
const providerUrl = 'https://www.tradingview.com'
const exampleSymbols = ['NASDAQ:AAPL', 'FX_IDC:EURUSD']
const intervalOptions = { '15': '15 minutes', '60': '1 hour', D: '1 day', W: '1 week' } as const
const symbolPattern = /^[A-Z0-9][A-Z0-9_.-]{0,24}:[A-Z0-9][A-Z0-9._!+-]{0,43}$/

type Interval = keyof typeof intervalOptions
type ActiveChart = { symbol: string; interval: Interval; nonce: string }
type LoadState = 'loading' | 'ready' | 'unavailable'

function symbolFromLocation() {
  const [, query] = window.location.hash.split('?', 2)
  const symbol = new URLSearchParams(query).get('symbol')?.trim().toUpperCase() ?? ''
  return symbolPattern.test(symbol) ? symbol : ''
}

function tradingViewChartUrl(symbol: string) {
  const url = new URL('/chart/', providerUrl)
  url.searchParams.set('symbol', symbol)
  return url.href
}

function widgetDocument({ symbol, interval, nonce }: ActiveChart) {
  const options = {
    autosize: true,
    symbol,
    interval,
    timezone: 'Etc/UTC',
    theme: 'light',
    style: '1',
    locale: 'en',
    allow_symbol_change: false,
    hide_top_toolbar: true,
    hide_side_toolbar: true,
    details: false,
    hotlist: false,
    calendar: false,
    save_image: false,
    support_host: providerUrl,
  }

  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="referrer" content="no-referrer">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'nonce-${nonce}' ${scriptUrl}; style-src 'unsafe-inline'; frame-src https://www.tradingview-widget.com ${providerUrl}; base-uri 'none'; form-action 'none'">
  <style>html,body{height:100%;margin:0}.tradingview-widget-container,.tradingview-widget-container__widget{height:100%;width:100%}</style>
</head>
<body>
  <div class="tradingview-widget-container">
    <div class="tradingview-widget-container__widget"></div>
  </div>
  <script nonce="${nonce}">
    const script = document.createElement('script');
    script.src = ${JSON.stringify(scriptUrl)};
    script.async = true;
    script.textContent = ${JSON.stringify(JSON.stringify(options)).replaceAll('<', '\\u003c')};
    script.addEventListener('load', () => parent.postMessage('europortfolio-tradingview-ready', '*'));
    script.addEventListener('error', () => parent.postMessage('europortfolio-tradingview-unavailable', '*'));
    document.querySelector('.tradingview-widget-container').append(script);
  </script>
</body>
</html>`
}

export const MarketCharts: ComponentType<PageProps> = function MarketCharts() {
  const [symbol, setSymbol] = useState(symbolFromLocation)
  const [interval, setInterval] = useState<Interval>('D')
  const [active, setActive] = useState<ActiveChart | null>(null)
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [formError, setFormError] = useState('')
  const frame = useRef<HTMLIFrameElement>(null)

  useEffect(() => {
    function changeSymbol() {
      setSymbol(symbolFromLocation())
      setActive(null)
      setFormError('')
    }

    function receiveWidgetStatus(event: MessageEvent) {
      if (event.origin !== 'null' || event.source !== frame.current?.contentWindow) return
      if (event.data === 'europortfolio-tradingview-ready') setLoadState('ready')
      if (event.data === 'europortfolio-tradingview-unavailable') setLoadState('unavailable')
    }

    window.addEventListener('hashchange', changeSymbol)
    window.addEventListener('message', receiveWidgetStatus)
    return () => {
      window.removeEventListener('hashchange', changeSymbol)
      window.removeEventListener('message', receiveWidgetStatus)
    }
  }, [])

  useEffect(() => {
    if (!active || loadState !== 'loading') return
    const timeout = window.setTimeout(() => setLoadState('unavailable'), 12_000)
    return () => window.clearTimeout(timeout)
  }, [active, loadState])

  function openChart(nextSymbol: string, nextInterval: Interval) {
    const bytes = crypto.getRandomValues(new Uint8Array(16))
    const nonce = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
    setLoadState('loading')
    setActive({ symbol: nextSymbol, interval: nextInterval, nonce })
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const exactSymbol = symbol.trim().toUpperCase()
    if (!symbolPattern.test(exactSymbol)) {
      setFormError('Enter an exchange and ticker in EXCHANGE:SYMBOL format.')
      return
    }
    setSymbol(exactSymbol)
    setFormError('')
    openChart(exactSymbol, interval)
  }

  return (
    <div className="market-charts-page">
      <header className="page-header">
        <div>
          <h1>Market charts</h1>
          <p>View stock and currency charts from TradingView.</p>
        </div>
      </header>
      <section className="panel market-charts-controls" aria-labelledby="market-symbol-title">
        <h2 className="panel-title" id="market-symbol-title">TradingView symbol</h2>
        <form className="market-chart-form" onSubmit={submit}>
          <label className="field">
            <span>Exchange and ticker</span>
            <input
              name="symbol" value={symbol} maxLength={70} placeholder="NASDAQ:AAPL"
              autoComplete="off" autoCapitalize="characters" spellCheck={false}
              aria-invalid={Boolean(formError)} aria-describedby={formError ? 'market-symbol-error' : undefined}
              onChange={event => {
                setSymbol(event.target.value)
                setFormError('')
              }}
            />
          </label>
          <label className="field">
            <span>Candle interval</span>
            <select value={interval} onChange={event => setInterval(event.target.value as Interval)}>
              {Object.entries(intervalOptions).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          <button type="submit" className="button primary">{active ? 'Update chart' : 'Open chart'}</button>
        </form>
        {formError && <p className="market-chart-error" id="market-symbol-error" role="alert">{formError}</p>}
        <div className="market-chart-examples">
          <span>Examples</span>
          {exampleSymbols.map(example => (
            <button type="button" className="button" key={example} onClick={() => {
              setSymbol(example)
              setFormError('')
            }}>{example}</button>
          ))}
        </div>
        <p className="muted market-chart-note">Opening a chart sends its symbol and normal browser request information to TradingView. Saved prices and exchange rates drive your local P&L.</p>
      </section>
      {active ? (
        <section className="panel market-chart-panel" aria-label="TradingView chart">
          <div className="panel-heading">
            <div>
              <h2 className="panel-title">{active.symbol}</h2>
              <p className="panel-subtitle">Display only. Quote availability and delay depend on the exchange.</p>
            </div>
            <button type="button" className="icon-button" aria-label="Close chart" onClick={() => setActive(null)}><X size={17} /></button>
          </div>
          {loadState === 'unavailable' ? (
            <div className="market-chart-state" role="status">
              <CircleAlert size={20} aria-hidden="true" />
              <strong>TradingView chart unavailable</strong>
              <p>Check your connection or try loading the chart again.</p>
              <button type="button" className="button" onClick={() => openChart(active.symbol, active.interval)}>Retry chart</button>
            </div>
          ) : (
            <div className="market-chart-frame">
              {loadState === 'loading' && <p className="market-chart-loading" role="status">Loading TradingView…</p>}
              <iframe
                key={active.nonce} ref={frame} title={`TradingView chart for ${active.symbol}`}
                srcDoc={widgetDocument(active)} sandbox="allow-scripts" referrerPolicy="no-referrer"
              />
            </div>
          )}
          <div className="market-chart-attribution">
            Market data and chart by TradingView.{' '}
            <a href={tradingViewChartUrl(active.symbol)} target="_blank" rel="noopener noreferrer">View symbol on TradingView</a>
          </div>
        </section>
      ) : (
        <div className="panel market-chart-state">
          <ChartCandlestick size={22} aria-hidden="true" />
          <p>Enter a symbol and open the chart when you’re ready to connect to TradingView.</p>
        </div>
      )}
    </div>
  )
}
