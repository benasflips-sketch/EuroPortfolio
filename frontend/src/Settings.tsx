import { ArrowDownToLine, ArrowUpRight, Database, Download, FileUp, FlaskConical, Globe, Plus, Radio, RefreshCw, SlidersHorizontal, Upload } from 'lucide-react'
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { api, saveSettings } from './api'
import { dateLabel, money, number } from './format'
import { isoToday, LedgerDialog, saveDownload } from './LedgerDialog'
import { CURRENCIES, QUOTE_CURRENCIES, type MarketDataStatus, type PageProps, type Price, type Rate, type SettingsData } from './types'
import './ledger.css'

const LOCALES: Record<string, string> = {
  'en-IE': 'English (Ireland)',
  'en-GB': 'English (United Kingdom)',
  'en-US': 'English (United States)',
  'de-DE': 'Deutsch (Deutschland)',
  'fr-FR': 'Français (France)',
  'es-ES': 'Español (España)',
  'it-IT': 'Italiano (Italia)',
  'nl-NL': 'Nederlands (Nederland)',
  'pt-PT': 'Português (Portugal)',
  'sv-SE': 'Svenska (Sverige)',
  'pl-PL': 'Polski (Polska)',
  'lt-LT': 'Lietuvių (Lietuva)',
  'ja-JP': '日本語 (日本)',
}

type SettingsAction = { busy: string; error: string; run: (id: string, operation: () => Promise<void>) => Promise<void> }

function useSettingsAction(): SettingsAction {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  return {
    busy,
    error,
    async run(id, operation) {
      setBusy(id)
      setError('')
      try {
        await operation()
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : 'Could not complete the request.')
      } finally {
        setBusy('')
      }
    },
  }
}

function SettingsPanel({ icon, title, description, children }: { icon: ReactNode; title: string; description: string; children: ReactNode }) {
  return (
    <section className="panel ledger-settings-panel">
      <div className="ledger-settings-heading">
        <span className="ledger-settings-icon">{icon}</span>
        <div>
          <h2 className="panel-title">{title}</h2>
          <p>{description}</p>
        </div>
      </div>
      {children}
    </section>
  )
}

function ErrorMessage({ text }: { text: string }) {
  return text ? <p className="ledger-error" role="alert">{text}</p> : null
}

function updateInterval(seconds: number) {
  const minutes = Math.round(seconds / 60)
  return minutes <= 1 ? 'minute' : `${minutes} minutes`
}

function LiveMarketData({ data, workspace, refresh, notify }: PageProps) {
  const [key, setKey] = useState('')
  const [pendingStream, setPendingStream] = useState<boolean | null>(null)
  const { busy, error, run } = useSettingsAction()
  const market = data.market_data
  const streaming = pendingStream ?? data.settings.stream_market_data ?? false
  const streamLabels = {
    off: 'Periodic quote refresh',
    connecting: 'Connecting to the live stream…',
    waiting: 'Waiting for live quotes',
    live: 'Receiving live quotes',
    fallback: 'Live stream unavailable. Using periodic refresh.',
  }
  const streamDate = new Intl.DateTimeFormat(data.settings.number_locale, {
    dateStyle: 'medium', timeStyle: 'medium',
  })
  const checkedAt = market.checked_at && new Intl.DateTimeFormat(data.settings.number_locale, {
    dateStyle: 'medium', timeStyle: 'short',
  }).format(new Date(market.checked_at))

  function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('connect', async () => {
      await api('/market-data/connection', workspace, { method: 'PUT', body: JSON.stringify({ api_key: key.trim() }) })
      setKey('')
      if (market.connected) await api('/market-data/refresh', workspace, { method: 'POST' })
      await refresh()
      notify('Twelve Data API key saved.')
    })
  }

  function checkNow() {
    void run('refresh', async () => {
      const result = await api<MarketDataStatus & { cached: boolean }>('/market-data/refresh', workspace, { method: 'POST' })
      await refresh()
      if (result.cached) notify('Checked recently. Try again in about a minute.')
    })
  }

  function disconnect() {
    void run('disconnect', async () => {
      await api('/market-data/connection', workspace, { method: 'DELETE' })
      setKey('')
      await refresh()
      notify('Automatic market updates disconnected.')
    })
  }

  function setAutoRefresh(enabled: boolean) {
    void run('auto', async () => {
      await saveSettings(workspace, data.settings, { auto_refresh: enabled })
      await refresh()
      notify(enabled ? 'Prices update automatically while the app is open.' : 'Automatic updates paused. Use Refresh quotes to update.')
    })
  }

  function setStreaming(enabled: boolean) {
    setPendingStream(enabled)
    void run('stream', async () => {
      try {
        await api('/market-data/stream', workspace, { method: 'PUT', body: JSON.stringify({ enabled }) })
        await refresh()
      } finally {
        setPendingStream(null)
      }
    })
  }

  return (
    <SettingsPanel icon={<Radio size={19} />} title="Live market data" description="Refresh portfolio prices and FX rates through Twelve Data.">
      {market.connected && (
        <div className="ledger-settings-form market-data-status" aria-live="polite">
          <div className="credit-meter" title="Twelve Data credits used today">
            <span><strong>{market.credits_used.toLocaleString()}</strong> of {market.daily_credits.toLocaleString()} credits used today</span>
            <span className="live-meter" aria-hidden><span style={{ width: `${Math.min(100, market.daily_credits ? market.credits_used / market.daily_credits * 100 : 0)}%` }} /></span>
          </div>
          <label>
            <input type="checkbox" checked={data.settings.auto_refresh !== false} disabled={Boolean(busy)}
              onChange={event => setAutoRefresh(event.target.checked)} /> Update prices automatically
          </label>
          <p className="ledger-help">Checks due quotes about every minute while the app is open. Off: prices only change when you refresh.</p>
          <label>
            <input type="checkbox" checked={streaming} disabled={Boolean(busy)}
              onChange={event => setStreaming(event.target.checked)} /> Stream live quotes
          </label>
          <p className="ledger-help">Streaming requires WebSocket access for your symbols on your Twelve Data plan.</p>
          <strong>{streamLabels[market.stream?.state ?? 'off']}</strong>
          {market.stream?.last_tick && <p className="ledger-help">
            Latest streamed quote {streamDate.format(new Date(market.stream.last_tick * 1000))}
          </p>}
          {market.stream?.issue && <p className="ledger-help">{market.stream.issue}</p>}
          <strong>{checkedAt ? `Last checked ${checkedAt}` : 'API key saved'}</strong>
          {checkedAt && <p className="ledger-help">
            Saved {market.prices} {market.prices === 1 ? 'price' : 'prices'} and {market.rates} {market.rates === 1 ? 'FX rate' : 'FX rates'}.
            {market.remaining > 0 && ` ${market.remaining} more will follow in the next checks.`}
          </p>}
          {market.interval_s != null && <p className="ledger-help">
            While an exchange is open, its prices update about every {updateInterval(market.interval_s)}; FX rates every 15 minutes.
            {' '}{market.credits_used} of {market.daily_credits} daily Twelve Data credits used today.
          </p>}
          {checkedAt && !market.prices && !market.rates && !market.issues.length && (
            <p className="ledger-help">Add a holding with a ticker and exchange to start tracking its price.</p>
          )}
          {market.issues.length > 0 && <ul className="market-data-issues ledger-help">
            {market.issues.slice(0, 6).map((issue, index) => <li key={index}>{issue}</li>)}
            {market.issues.length > 6 && <li>{market.issues.length - 6} more symbols need attention.</li>}
          </ul>}
          <div className="ledger-settings-actions">
            <button type="button" className="button primary" disabled={Boolean(busy)} onClick={checkNow}>
              <RefreshCw size={15} />{busy === 'refresh' ? 'Refreshing…' : 'Refresh quotes'}
            </button>
            <button type="button" className="button" disabled={Boolean(busy)} onClick={disconnect}>Disconnect</button>
          </div>
        </div>
      )}
      <form className={`ledger-settings-form${market.connected ? ' ledger-settings-divided' : ''}`} onSubmit={connect}>
        <label className="ledger-field">
          <span>Twelve Data API key</span>
          <input type="password" autoComplete="off" autoCapitalize="none" spellCheck={false} required maxLength={128}
            value={key} onChange={event => setKey(event.target.value)} />
        </label>
        <p className="ledger-help">While EuroPortfolio is open, it refreshes listings whose exchange is trading, fetches closing prices once after the close, and paces requests so the free plan’s 800 daily credits last the whole day. Exchange coverage and delays depend on your plan.</p>
        <p className="ledger-help">The app stores your key locally and sends it to Twelve Data with each requested symbol or currency pair.</p>
        <div className="ledger-settings-actions">
          <button type="submit" className={market.connected ? 'button' : 'button primary'} disabled={!key.trim() || Boolean(busy)}>
            {busy === 'connect' ? 'Saving…' : market.connected ? 'Update key' : 'Connect Twelve Data'}
          </button>
        </div>
      </form>
      <ErrorMessage text={error} />
    </SettingsPanel>
  )
}

function Preferences({ data, workspace, refresh, notify }: PageProps) {
  const [settings, setSettings] = useState(data.settings)
  const { busy, error, run } = useSettingsAction()
  const changed = Object.keys(settings).some(key => settings[key as keyof SettingsData] !== data.settings[key as keyof SettingsData])
  const update = <Key extends keyof SettingsData>(key: Key, value: SettingsData[Key]) => setSettings(current => ({ ...current, [key]: value }))

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('preferences', async () => {
      await api('/settings', workspace, { method: 'PUT', body: JSON.stringify(settings) })
      await refresh()
      notify('Settings saved.')
    })
  }

  return (
    <SettingsPanel icon={<SlidersHorizontal size={19} />} title="Preferences" description="Reporting currency, formatting, and calculation method.">
      <form className="ledger-settings-form" onSubmit={submit}>
        <div className="ledger-fields">
          <label className="ledger-field">
            <span>Base reporting currency</span>
            <select value={settings.base_currency} onChange={event => update('base_currency', event.target.value as SettingsData['base_currency'])}>
              {CURRENCIES.map(currency => <option key={currency}>{currency}</option>)}
            </select>
          </label>
          <label className="ledger-field">
            <span>Cost-basis method</span>
            <select value={settings.cost_basis} onChange={event => update('cost_basis', event.target.value as SettingsData['cost_basis'])}>
              <option value="fifo">First in, first out (FIFO)</option>
              <option value="average">Weighted average</option>
            </select>
          </label>
          <label className="ledger-field">
            <span>Theme</span>
            <select value={settings.theme} onChange={event => update('theme', event.target.value as SettingsData['theme'])}>
              <option value="dark">Dark</option>
              <option value="light">Light</option>
              <option value="system">System preference</option>
            </select>
          </label>
          <label className="ledger-field">
            <span>Number format</span>
            <select value={settings.number_locale} onChange={event => update('number_locale', event.target.value)}>
              {!Object.hasOwn(LOCALES, settings.number_locale) && <option>{settings.number_locale}</option>}
              {Object.entries(LOCALES).map(([locale, label]) => <option key={locale} value={locale}>{label}</option>)}
            </select>
          </label>
          <label className="ledger-field">
            <span>Date format</span>
            <select value={settings.date_format} onChange={event => update('date_format', event.target.value as SettingsData['date_format'])}>
              <option value="locale">Regional format</option>
              <option value="iso">ISO (YYYY-MM-DD)</option>
            </select>
          </label>
          <label className="ledger-field">
            <span>Historical FX provider</span>
            <select value={settings.provider} onChange={event => update('provider', event.target.value as SettingsData['provider'])}>
              <option value="ecb">European Central Bank</option>
              <option value="manual">Manual history only</option>
            </select>
          </label>
          <label className="ledger-field ledger-check">
            <span>Motion</span>
            <span><input type="checkbox" checked={Boolean(settings.reduce_motion)} onChange={event => update('reduce_motion', event.target.checked)} /> Reduce motion</span>
            <small>Turns off chart and control animations.</small>
          </label>
          <label className="ledger-field">
            <span>Custom benchmark ticker</span>
            <input maxLength={32} placeholder="Optional" value={settings.benchmark_ticker}
              onChange={event => update('benchmark_ticker', event.target.value.toUpperCase())} />
            <small>Optional third line next to MSCI World and S&amp;P 500 in Analytics. Use an index or ETF with price data.</small>
          </label>
          <label className="ledger-field">
            <span>Benchmark exchange</span>
            <input maxLength={32} placeholder="Optional" value={settings.benchmark_exchange}
              onChange={event => update('benchmark_exchange', event.target.value.toUpperCase())} />
          </label>
        </div>
        {Object.keys(data.settings.asset_colors ?? {}).length > 0 && <p className="ledger-help">
          {Object.keys(data.settings.asset_colors ?? {}).length} holding icon{Object.keys(data.settings.asset_colors ?? {}).length === 1 ? ' has' : 's have'} a custom colour.{' '}
          <button type="button" className="text-button" disabled={Boolean(busy)} onClick={() => void run('colors', async () => {
            await saveSettings(workspace, data.settings, { asset_colors: {} })
            await refresh()
            notify('Icon colours reset to automatic.')
          })}>Reset to automatic</button>
        </p>}
        <ErrorMessage text={error} />
        <div className="ledger-settings-actions">
          <button type="submit" className="button primary" disabled={!changed || Boolean(busy)}>
            {busy ? 'Saving…' : 'Save preferences'}
          </button>
        </div>
      </form>
    </SettingsPanel>
  )
}

function blankPrice(currency: Price['currency']): Price {
  return { ticker: '', exchange: '', date: isoToday(), currency, price: '', source: 'manual' }
}

function Prices({ data, workspace, refresh, notify }: PageProps) {
  const requestedQuote = new URLSearchParams(window.location.hash.split('?', 2)[1]).get('quote')
  const requestedHolding = data.holdings.find(holding => holding.holding_key === requestedQuote)
  const requestedHoldingKey = requestedHolding?.holding_key
  const [quote, setQuote] = useState(() => requestedHolding
    ? { ...blankPrice(requestedHolding.currency), ticker: requestedHolding.ticker || requestedHolding.isin, exchange: requestedHolding.exchange }
    : blankPrice(data.settings.base_currency))
  const [priceFile, setPriceFile] = useState<File | null>(null)
  const [fileVersion, setFileVersion] = useState(0)
  const { error, busy, run } = useSettingsAction()
  const [priceLimit, setPriceLimit] = useState(50)
  const rows = useMemo(() => [...data.prices].sort((a, b) => b.date.localeCompare(a.date) || a.ticker.localeCompare(b.ticker)), [data.prices])
  const assets = useMemo(() => [...new Map(data.transactions.filter(item => item.ticker && (item.type === 'buy' || item.type === 'sell')).map(item => [
    `${item.ticker}:${item.exchange}`, { ticker: item.ticker, exchange: item.exchange, currency: item.currency },
  ])).entries()], [data.transactions])
  const assetKey = assets.some(([key]) => key === `${quote.ticker}:${quote.exchange}`) ? `${quote.ticker}:${quote.exchange}` : ''

  useEffect(() => {
    if (requestedHoldingKey) document.getElementById('manual-price')?.scrollIntoView({ block: 'center' })
  }, [requestedHoldingKey])

  function update<Key extends keyof Price>(key: Key, value: Price[Key]) {
    setQuote(current => ({ ...current, [key]: value }))
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('price', async () => {
      await api('/prices', workspace, {
        method: 'PUT',
        body: JSON.stringify({ ...quote, ticker: quote.ticker.trim(), exchange: quote.exchange.trim() }),
      })
      await refresh()
      setQuote(blankPrice(data.settings.base_currency))
      notify('Market price saved.')
    })
  }

  function importPrices(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!priceFile) return
    void run('import', async () => {
      const csv = await priceFile.text()
      if (csv.length > 2_000_000) throw new Error('Choose a CSV with at most 2,000,000 characters.')
      const result = await api<{ count: number }>('/prices/import', workspace, {
        method: 'POST',
        body: JSON.stringify({ csv }),
      })
      await refresh()
      setPriceFile(null)
      setFileVersion(version => version + 1)
      notify(`Imported ${result.count} market price${result.count === 1 ? '' : 's'}.`)
    })
  }

  return (
    <SettingsPanel icon={<Database size={19} />} title="Market prices" description="Add current or historical quotes for your holdings and benchmark.">
      <form className="ledger-settings-form" onSubmit={save} id="manual-price">
        <div className="ledger-fields ledger-market-fields">
          {!!assets.length && (
            <label className="ledger-field ledger-field-wide">
              <span>Use an existing asset</span>
              <select value={assetKey} onChange={event => {
                const asset = assets.find(([key]) => key === event.target.value)?.[1]
                if (asset) setQuote(current => ({ ...current, ...asset }))
                else setQuote(blankPrice(data.settings.base_currency))
              }}>
                <option value="">Enter a ticker</option>
                {assets.map(([key, asset]) => <option key={key} value={key}>{asset.ticker}{asset.exchange && ` · ${asset.exchange}`}</option>)}
              </select>
            </label>
          )}
          <label className="ledger-field">
            <span>Ticker *</span>
            <input required maxLength={32} value={quote.ticker} onChange={event => update('ticker', event.target.value.toUpperCase())} />
          </label>
          <label className="ledger-field">
            <span>Exchange</span>
            <input maxLength={32} value={quote.exchange} onChange={event => update('exchange', event.target.value.toUpperCase())} />
          </label>
          <label className="ledger-field">
            <span>Date *</span>
            <input type="date" required max={isoToday()} value={quote.date} onChange={event => update('date', event.target.value)} />
          </label>
          <label className="ledger-field">
            <span>Quote currency</span>
            <select value={quote.currency} onChange={event => update('currency', event.target.value as Price['currency'])}>
              {QUOTE_CURRENCIES.map(currency => <option key={currency} value={currency}>{currency === 'GBX' ? 'GBX (British pence)' : currency}</option>)}
            </select>
          </label>
          <label className="ledger-field">
            <span>Price per share *</span>
            <input type="number" step="any" min={0} required value={quote.price} onChange={event => update('price', event.target.value)} />
            {quote.currency === 'GBX' && <small>Enter the price in pence, for example 120 for £1.20.</small>}
          </label>
        </div>
        <div className="ledger-settings-actions">
          <button type="submit" className="button" disabled={Boolean(busy)}><Plus size={16} />{busy === 'price' ? 'Saving…' : 'Save price'}</button>
        </div>
      </form>
      <form className="ledger-settings-form ledger-settings-divided" onSubmit={importPrices}>
        <label className="ledger-field">
          <span>Import historical prices</span>
          <input key={fileVersion} type="file" accept=".csv,text/csv" onChange={event => setPriceFile(event.target.files?.[0] ?? null)} />
          <small>Use the ticker, exchange, date, currency, and price columns with YYYY-MM-DD dates. Use GBX for pence quotes and GBP for pound quotes.</small>
        </label>
        <div className="ledger-settings-actions">
          <button type="submit" className="button" disabled={!priceFile || Boolean(busy)}><FileUp size={16} />{busy === 'import' ? 'Importing…' : 'Import prices'}</button>
        </div>
      </form>
      <ErrorMessage text={error} />
      <details className="ledger-settings-details">
        <summary>Stored prices ({rows.length})</summary>
        {rows.length ? (
          <div className="table-scroll ledger-market-table">
            <table className="data-table">
              <thead><tr><th>Ticker</th><th>Exchange</th><th>Date</th><th>Price</th><th>Currency</th><th>Source</th><th><span className="ledger-sr-only">Actions</span></th></tr></thead>
              <tbody>
                {rows.slice(0, priceLimit).map(row => (
                  <tr key={`${row.ticker}/${row.exchange}/${row.date}`}>
                    <td>{row.ticker}</td><td>{row.exchange || '—'}</td><td>{dateLabel(row.date, data.settings)}</td>
                    <td>{money(row.price, row.currency, data.settings.number_locale, 4)}</td><td>{row.currency}</td><td>{row.source === 'twelvedata' ? 'Twelve Data' : row.source}</td>
                    <td>
                      <button className="ledger-text-link" type="button" onClick={() => {
                        setQuote(row)
                        document.getElementById('manual-price')?.scrollIntoView({ block: 'center' })
                      }}>
                        Edit <ArrowUpRight size={13} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="ledger-help">No market prices have been added.</p>}
        {rows.length > priceLimit && <button className="button compact ledger-market-more" type="button" onClick={() => setPriceLimit(limit => limit + 50)}>Show more prices</button>}
      </details>
    </SettingsPanel>
  )
}

function blankRate(): Rate {
  return { date: isoToday(), currency: 'USD', rate: '', source: 'manual' }
}

function rateSourceLabel(source: Rate['source']) {
  if (source === 'ecb') return 'ECB'
  if (source === 'twelvedata') return 'Twelve Data'
  if (source === 'manual') return 'Manual override'
  return source === 'demo' ? 'Fictional demo' : source
}

function Rates({ data, workspace, refresh, notify }: PageProps) {
  const [rate, setRate] = useState(blankRate)
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [rateLimit, setRateLimit] = useState(50)
  const { error, busy, run } = useSettingsAction()
  const rows = useMemo(() => [...data.rates].sort((a, b) =>
    b.date.localeCompare(a.date) || a.currency.localeCompare(b.currency) || Number(b.source === 'manual') - Number(a.source === 'manual'),
  ), [data.rates])
  const canRefresh = workspace === 'real' && data.settings.provider === 'ecb'
  const today = isoToday()
  const latest = rows.find(row => row.currency === rate.currency && row.date <= today)
  const latestAge = latest ? (Date.parse(today) - Date.parse(latest.date)) / 86_400_000 : null

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('rate', async () => {
      await api('/rates', workspace, { method: 'PUT', body: JSON.stringify({ ...rate, source: 'manual' }) })
      await refresh()
      setRate(blankRate())
      notify('Exchange-rate override saved.')
    })
  }

  function fetchRates(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run('refresh', async () => {
      const result = await api<{ count: number }>('/rates/refresh', workspace, {
        method: 'POST',
        body: JSON.stringify({ ...(start && { start }), ...(end && { end }) }),
      })
      await refresh()
      notify(result.count ? `Updated ${result.count} stored exchange rates.` : 'The exchange-rate cache is up to date.')
    })
  }

  return (
    <SettingsPanel icon={<Globe size={19} />} title="Exchange rates" description="Manage EUR reference rates and manual overrides for currencies in your portfolio.">
      {canRefresh && (
        <form className="ledger-settings-form" onSubmit={fetchRates}>
          <div className="ledger-fields">
            <label className="ledger-field">
              <span>Historical start date</span>
              <input type="date" min="1999-01-04" max={end || isoToday()} value={start} onChange={event => setStart(event.target.value)} />
            </label>
            <label className="ledger-field">
              <span>Historical end date</span>
              <input type="date" min={start || '1999-01-04'} max={isoToday()} value={end} onChange={event => setEnd(event.target.value)} />
            </label>
          </div>
          <p className="ledger-help">Leave the dates blank to refresh ECB reference rates for your portfolio. Historical lookups use an eligible rate on or before the transaction date, with manual overrides taking precedence on the same date.</p>
          <div className="ledger-settings-actions"><button type="submit" className="button" disabled={Boolean(busy)}>
            <RefreshCw size={16} />{busy === 'refresh' ? 'Refreshing…' : 'Refresh ECB rates'}
          </button></div>
        </form>
      )}
      <form className={`ledger-settings-form${canRefresh ? ' ledger-settings-divided' : ''}`} onSubmit={save} id="manual-rate">
        <div className="ledger-fields">
          <label className="ledger-field">
            <span>Currency</span>
            <select value={rate.currency} onChange={event => setRate(current => ({ ...current, currency: event.target.value as Rate['currency'] }))}>
              {CURRENCIES.filter(currency => currency !== 'EUR').map(currency => <option key={currency}>{currency}</option>)}
            </select>
          </label>
          <label className="ledger-field">
            <span>Date *</span>
            <input type="date" required max={isoToday()} value={rate.date} onChange={event => setRate(current => ({ ...current, date: event.target.value }))} />
          </label>
          <label className="ledger-field">
            <span>EUR per 1 {rate.currency} *</span>
            <input type="number" min={0} step="any" required value={rate.rate} onChange={event => setRate(current => ({ ...current, rate: event.target.value }))} />
          </label>
        </div>
        <p className="ledger-help">
          The GBP reference rate also supplies GBX. EuroPortfolio divides the GBP rate by 100 to get euros per penny.
        </p>
        <p className="ledger-help">
          {latest
            ? `Latest stored ${rate.currency} rate · ${dateLabel(latest.date, data.settings)} · ${rateSourceLabel(latest.source)} · ${latestAge === 0 ? 'today' : `${latestAge} ${latestAge === 1 ? 'day' : 'days'} old`}`
            : `No stored rate for ${rate.currency}.`}
        </p>
        <div className="ledger-settings-actions"><button type="submit" className="button" disabled={Boolean(busy)}>
          <Plus size={16} />{busy === 'rate' ? 'Saving…' : 'Save manual rate'}
        </button></div>
      </form>
      <ErrorMessage text={error} />
      <details className="ledger-settings-details">
        <summary>Stored exchange rates ({rows.length})</summary>
        {rows.length ? (
          <div className="table-scroll ledger-market-table">
            <table className="data-table">
              <thead><tr><th>Effective date</th><th>Currency</th><th>EUR per unit</th><th>Source</th><th><span className="ledger-sr-only">Actions</span></th></tr></thead>
              <tbody>
                {rows.slice(0, rateLimit).map(row => (
                  <tr key={`${row.date}/${row.currency}/${row.source}`}>
                    <td>{dateLabel(row.date, data.settings)}</td><td>{row.currency}</td>
                    <td>{number(row.rate, data.settings.number_locale, 10)}</td><td>{rateSourceLabel(row.source)}</td>
                    <td>
                      <button className="ledger-text-link" type="button" onClick={() => {
                        setRate(row)
                        document.getElementById('manual-rate')?.scrollIntoView({ block: 'center' })
                      }}>
                        Override <ArrowUpRight size={13} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="ledger-help">No exchange rates have been stored.</p>}
        {rows.length > rateLimit && <button className="button compact ledger-market-more" type="button" onClick={() => setRateLimit(limit => limit + 50)}>Show more exchange rates</button>}
      </details>
    </SettingsPanel>
  )
}

function Backup({ workspace, refresh, notify, setWorkspace }: PageProps) {
  const [restoreFile, setRestoreFile] = useState<File | null>(null)
  const { error, busy, run } = useSettingsAction()

  function download() {
    void run('backup', async () => {
      const backup = await api<unknown>('/backup', workspace)
      saveDownload(JSON.stringify(backup, null, 2), 'application/json', `europortfolio-${workspace}-${isoToday()}.json`)
      notify('Portfolio backup downloaded.')
    })
  }

  function restore() {
    if (!restoreFile) return
    void run('restore', async () => {
      const backup = JSON.parse(await restoreFile.text()) as unknown
      await api('/restore', workspace, { method: 'POST', body: JSON.stringify(backup) })
      await refresh()
      setRestoreFile(null)
      notify('Portfolio backup restored.')
    })
  }

  return (
    <SettingsPanel icon={<Download size={19} />} title="Data and privacy" description="Your portfolio is stored in the local database. Back up or restore the active portfolio.">
      <div className="ledger-settings-actions">
        <button type="button" className="button" onClick={download} disabled={Boolean(busy)}><ArrowDownToLine size={16} />{busy === 'backup' ? 'Downloading…' : 'Download backup'}</button>
        <label className="button ledger-file-button">
          <Upload size={16} /> Restore backup
          <input type="file" accept=".json,application/json" aria-label="Select backup file" disabled={Boolean(busy)}
            onChange={event => {
              setRestoreFile(event.target.files?.[0] ?? null)
              event.target.value = ''
            }} />
        </label>
      </div>
      {!restoreFile && <ErrorMessage text={error} />}
      <div className="ledger-demo-control">
        <FlaskConical size={18} />
        <div>
          <strong>{workspace === 'demo' ? 'Fictional demo portfolio' : 'Demonstration portfolio'}</strong>
          <p>{workspace === 'demo' ? 'Switch back to your real portfolio to see your own records.' : 'Explore EuroPortfolio with fictional transactions, prices and exchange rates.'}</p>
        </div>
        <button type="button" className="button" disabled={Boolean(busy)} onClick={() => setWorkspace(workspace === 'demo' ? 'real' : 'demo')}>
          {workspace === 'demo' ? 'Open real portfolio' : 'Open demo portfolio'}<ArrowUpRight size={15} />
        </button>
      </div>
      {restoreFile && (
        <LedgerDialog title="Restore portfolio backup" onClose={() => setRestoreFile(null)} busy={Boolean(busy)}>
          <div className="ledger-dialog-body">
            <p>Restore <strong>{restoreFile.name}</strong> to the {workspace === 'demo' ? 'fictional demo' : 'real'} portfolio? This replaces its transactions, prices, exchange rates, and preferences.</p>
            <ErrorMessage text={error} />
          </div>
          <div className="ledger-dialog-footer">
            <button type="button" className="button" disabled={Boolean(busy)} onClick={() => setRestoreFile(null)}>Cancel</button>
            <button type="button" className="button ledger-danger-button" disabled={Boolean(busy)} onClick={restore}>{busy === 'restore' ? 'Restoring…' : 'Replace portfolio data'}</button>
          </div>
        </LedgerDialog>
      )}
    </SettingsPanel>
  )
}

export function Settings(props: PageProps) {
  useEffect(() => {
    const section = new URLSearchParams(window.location.hash.split('?', 2)[1]).get('section')
    if (section === 'market') document.getElementById('market-data')?.scrollIntoView({ block: 'start' })
  }, [])
  return (
    <div className="ledger-page" key={props.workspace}>
      <header className="page-header ledger-page-header">
        <div><h1>Settings</h1><p>Configure your portfolio, market data and local backups.</p></div>
      </header>
      <div className="ledger-settings-grid">
        {props.workspace === 'real' && <div id="market-data" className="settings-anchor"><LiveMarketData {...props} /></div>}
        <Preferences key={JSON.stringify(props.data.settings)} {...props} />
        <Prices {...props} />
        <Rates {...props} />
        <Backup {...props} />
      </div>
    </div>
  )
}
