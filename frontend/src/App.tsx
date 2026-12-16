import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity, ArrowLeftRight, ChartNoAxesCombined, ChevronDown, CircleAlert, Download, FlaskConical,
  LayoutDashboard, LockKeyhole, Menu, Moon, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Search, Settings2,
  Sun, Undo2, Wallet, X,
} from 'lucide-react'
import { api, apiUrl } from './api'
import { CommandPalette } from './CommandPalette'
import type { Command } from './CommandPalette'
import { Dashboard } from './Dashboard'
import { CURRENCIES } from './types'
import type { Currency, MarketStreamStatus, NoticeAction, Portfolio, SettingsData, Workspace } from './types'

// The server decides which quotes are due; checking each minute lets open markets update promptly.
const MARKET_REFRESH_MS = 65 * 1000

const Holdings = lazy(() => import('./Insights').then((module) => ({ default: module.Holdings })))
const Analytics = lazy(() => import('./Insights').then((module) => ({ default: module.Analytics })))
const Dividends = lazy(() => import('./Insights').then((module) => ({ default: module.Dividends })))
const Settings = lazy(() => import('./Settings').then((module) => ({ default: module.Settings })))
const Transactions = lazy(() => import('./Transactions').then((module) => ({ default: module.Transactions })))

const pages = [
  { id: 'dashboard', label: 'Overview', icon: LayoutDashboard, component: Dashboard },
  { id: 'holdings', label: 'Holdings', icon: Wallet, component: Holdings },
  { id: 'transactions', label: 'Transactions', icon: ArrowLeftRight, component: Transactions },
  { id: 'analytics', label: 'Analytics', icon: ChartNoAxesCombined, component: Analytics },
  { id: 'dividends', label: 'Dividends', icon: Activity, component: Dividends },
  { id: 'settings', label: 'Settings', icon: Settings2, component: Settings },
] as const

function currentPage() {
  const id = window.location.hash.slice(1).split('?')[0]
  return pages.find((item) => item.id === id) ?? pages[0]
}

function initialWorkspace(): Workspace {
  return sessionStorage.getItem('europortfolio-workspace') === 'demo' ? 'demo' : 'real'
}

function LiveCard({ data, workspace }: { data: Portfolio | null; workspace: Workspace }) {
  if (!data) return null
  const market = data.market_data
  const openMarkets = (data.markets ?? []).filter(session => session.open).length
  const venues = data.markets?.length ?? 0
  const state = workspace === 'demo' ? 'Fictional prices'
    : !market?.connected ? 'Not connected'
    : market.stream?.state === 'live' ? 'Live quotes'
    : market.issues.length ? 'Needs attention'
    : data.settings.auto_refresh === false ? 'Manual updates' : 'Auto updates'
  const tone = workspace === 'demo' ? 'idle' : !market?.connected ? 'off' : market.issues.length ? 'warn' : 'on'
  return <a className="live-card" href="#settings?section=market" title="Market data settings">
    <span className="live-row"><i className={`live-dot ${tone}`} aria-hidden /><strong>{state}</strong></span>
    {workspace === 'real' && market?.connected && <span className="live-meta">
      {market.credits_used.toLocaleString()} / {market.daily_credits.toLocaleString()} credits today
      <span className="live-meter" aria-hidden><span style={{ width: `${Math.min(100, market.daily_credits ? market.credits_used / market.daily_credits * 100 : 0)}%` }} /></span>
    </span>}
    {venues > 0 && <span className="live-meta">{openMarkets} of {venues} market{venues === 1 ? '' : 's'} open</span>}
  </a>
}

function Sidebar({
  active, collapsed, open, onClose, onCollapse, workspace, setWorkspace, data,
}: {
  data: Portfolio | null
  active: string
  collapsed: boolean
  open: boolean
  onClose: () => void
  onCollapse: () => void
  workspace: Workspace
  setWorkspace: (workspace: Workspace) => void
}) {
  const workspaceLabel = workspace === 'demo' ? 'Demo portfolio' : 'Personal portfolio'
  const WorkspaceIcon = workspace === 'demo' ? FlaskConical : LockKeyhole

  return (
    <>
      {open && <button className="mobile-backdrop" aria-label="Close navigation" onClick={onClose} />}
      <aside className={`sidebar ${open ? 'sidebar-open' : ''}`} aria-label="Sidebar">
        <a className="brand" href="#dashboard" aria-label="EuroPortfolio overview" onClick={onClose}>
          <img src="/mark.svg" alt="" width="29" height="29" />
          <span className="brand-name">EuroPortfolio</span>
        </a>
        <div className="sidebar-content">
          <div className="nav-heading">WORKSPACE</div>
          <nav className="sidebar-nav" aria-label="Workspace">
            {pages.slice(0, -1).map(({ id, label, icon: Icon }) => (
              <a key={id} href={`#${id}`} title={label} onClick={onClose} aria-current={active === id ? 'page' : undefined}>
                <Icon size={18} strokeWidth={1.75} /><span>{label}</span>
              </a>
            ))}
          </nav>
          <div className="sidebar-bottom">
            {!collapsed && <LiveCard data={data} workspace={workspace} />}
            <nav className="sidebar-nav" aria-label="Preferences">
              <a href="#settings" title="Settings" onClick={onClose} aria-current={active === 'settings' ? 'page' : undefined}>
                <Settings2 size={18} strokeWidth={1.75} /><span>Settings</span>
              </a>
            </nav>
            <div className="sidebar-divider" />
            <button type="button" className="workspace-picker" onClick={() => {
              setWorkspace(workspace === 'demo' ? 'real' : 'demo')
              onClose()
            }} title={workspace === 'demo' ? 'Return to personal portfolio' : 'Open fictional demo'}>
              <span className="workspace-icon"><WorkspaceIcon size={17} strokeWidth={1.7} /></span>
              <span className="workspace-text"><strong>{workspaceLabel}</strong><small>{workspace === 'demo' ? 'Fictional data' : 'Local workspace'}</small></span>
              <ArrowLeftRight size={14} className="workspace-switch-icon" />
            </button>
            <button className="collapse-control" type="button" onClick={onCollapse} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
              {collapsed ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
              <span>Collapse sidebar</span>
            </button>
          </div>
        </div>
      </aside>
    </>
  )
}

export default function App() {
  const [page, setPage] = useState(currentPage)
  const [workspace, changeWorkspace] = useState<Workspace>(initialWorkspace)
  const [portfolio, setPortfolio] = useState<{ workspace: Workspace; data: Portfolio } | null>(null)
  const [failure, setFailure] = useState('')
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('europortfolio-sidebar') === 'collapsed')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [mediaDark, setMediaDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  const [displayTheme] = useState<'dark' | 'light'>(() =>
    localStorage.getItem('europortfolio-display-theme') === 'dark' ? 'dark' : 'light')
  const [notice, setNotice] = useState<{ message: string; action?: NoticeAction } | null>(null)
  const [palette, setPalette] = useState(false)
  const [saving, setSaving] = useState(false)
  const refreshVersion = useRef(0)
  const latestWorkspace = useRef(workspace)
  const attemptedEcbScope = useRef('')
  const toastTimer = useRef<number | undefined>(undefined)
  const data = portfolio?.workspace === workspace ? portfolio.data : null
  const preference = data?.settings.theme ?? portfolio?.data.settings.theme ?? displayTheme
  const theme = preference === 'system' ? (mediaDark ? 'dark' : 'light') : preference
  const needsForeignQuote = data?.prices.some((price) => price.currency !== 'EUR' && price.date <= data.summary.as_of)
  const firstFxDate = workspace === 'real' && data?.settings.provider === 'ecb'
    ? data.transactions.reduce<string | null>((earliest, transaction) => {
      if (transaction.status !== 'confirmed' || transaction.date > data.summary.as_of) return earliest
      if (transaction.currency === 'EUR' && data.settings.base_currency === 'EUR' && !needsForeignQuote) return earliest
      return earliest === null || transaction.date < earliest ? transaction.date : earliest
    }, null) : null
  const ecbScope = firstFxDate && data ? `${data.summary.as_of}/${firstFxDate}` : null
  const marketScope = workspace === 'real' && data?.market_data?.connected && data.settings.auto_refresh !== false
    ? JSON.stringify([
      data.settings.base_currency, data.settings.benchmark_ticker, data.settings.benchmark_exchange,
      data.holdings.map(({ ticker, exchange, currency }) => [ticker, exchange, currency]).sort(),
      data.summary.cash_breakdown.map(({ currency }) => currency).sort(),
    ])
    : null
  const streaming = Boolean(workspace === 'real' && data?.market_data?.connected && data?.settings.stream_market_data)

  const notify = useCallback((message: string, action?: NoticeAction) => {
    window.clearTimeout(toastTimer.current)
    setNotice({ message, action })
    toastTimer.current = window.setTimeout(() => setNotice(null), action ? 7000 : 4500)
  }, [])

  const refresh = useCallback(async () => {
    if (latestWorkspace.current !== workspace) return
    const version = ++refreshVersion.current
    try {
      const result = await api<Portfolio>('/portfolio', workspace)
      if (version === refreshVersion.current && latestWorkspace.current === workspace) {
        setPortfolio({ workspace, data: result })
        setFailure('')
      }
    } catch (error) {
      if (version === refreshVersion.current && latestWorkspace.current === workspace) {
        setFailure(error instanceof Error ? error.message : 'The portfolio could not be loaded.')
      }
      throw error
    }
  }, [workspace])

  function setWorkspace(next: Workspace) {
    if (latestWorkspace.current === next) return
    latestWorkspace.current = next
    refreshVersion.current++
    setFailure('')
    sessionStorage.setItem('europortfolio-workspace', next)
    changeWorkspace(next)
  }

  useEffect(() => {
    const handleHash = () => {
      setPage(currentPage())
      setMobileOpen(false)
    }
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false)
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPalette(open => !open)
        return
      }
      const target = event.target as HTMLElement | null
      const typing = target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))
      if (typing || event.metaKey || event.ctrlKey || event.altKey || document.querySelector('[role="dialog"]')) return
      const number = Number(event.key)
      if (number >= 1 && number <= pages.length) {
        event.preventDefault()
        window.location.hash = pages[number - 1].id
      } else if (event.key.toLowerCase() === 'n') {
        event.preventDefault()
        window.dispatchEvent(new Event('europortfolio:add'))
      } else if (event.key === '/') {
        event.preventDefault()
        setPalette(true)
      }
    }
    window.addEventListener('hashchange', handleHash)
    window.addEventListener('keydown', handleKey)
    const media = matchMedia('(prefers-color-scheme: dark)')
    const updateMedia = (event: MediaQueryListEvent) => setMediaDark(event.matches)
    media.addEventListener('change', updateMedia)
    return () => {
      window.removeEventListener('hashchange', handleHash)
      window.removeEventListener('keydown', handleKey)
      media.removeEventListener('change', updateMedia)
      window.clearTimeout(toastTimer.current)
    }
  }, [])

  useEffect(() => { void refresh().catch(() => undefined) }, [refresh])

  // The top bar's divider only appears once content scrolls underneath it.
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const update = () => setScrolled(window.scrollY > 4)
    update()
    window.addEventListener('scroll', update, { passive: true })
    return () => window.removeEventListener('scroll', update)
  }, [])

  useEffect(() => {
    if (!ecbScope || attemptedEcbScope.current === ecbScope) return
    attemptedEcbScope.current = ecbScope
    void api<{ cached: boolean }>('/rates/refresh', 'real', { method: 'POST' })
      .then(({ cached }) => cached ? undefined : refresh())
      .catch(() => undefined)
  }, [ecbScope, refresh])

  useEffect(() => {
    if (!marketScope) return
    let active = true
    let attemptedAt = 0
    let running = false
    let reloaded = false
    let retryTimer: number | undefined
    async function checkMarket() {
      if (running || Date.now() - attemptedAt < MARKET_REFRESH_MS) return
      attemptedAt = Date.now()
      running = true
      try {
        const result = await api<{ cached: boolean; retry_after_s?: number; attempted?: number }>('/market-data/refresh', 'real', { method: 'POST' })
        if (active && result.cached && result.retry_after_s) {
          window.clearTimeout(retryTimer)
          retryTimer = window.setTimeout(() => {
            attemptedAt = 0
            void checkMarket()
          }, result.retry_after_s * 1000)
        }
        if (active && (result.cached || result.attempted !== 0 || !reloaded)) {
          reloaded = true
          await refresh()
        }
      } catch {
        // A failed request leaves the previous local valuation on screen.
      } finally {
        running = false
      }
    }
    void checkMarket()
    const timer = window.setInterval(checkMarket, MARKET_REFRESH_MS)
    document.addEventListener('visibilitychange', checkMarket)
    return () => {
      active = false
      window.clearTimeout(retryTimer)
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', checkMarket)
    }
  }, [marketScope, refresh])

  useEffect(() => {
    if (!streaming) return
    let active = true
    let running = false
    let lastStatus = ''
    async function readStream() {
      if (running || document.visibilityState !== 'visible') return
      running = true
      try {
        const status = await api<MarketStreamStatus>('/market-data/stream', 'real')
        const signature = JSON.stringify(status)
        if (active && signature !== lastStatus) {
          await refresh()
          lastStatus = signature
        }
      } catch {
        // Try the local server again on the next check.
      } finally {
        running = false
      }
    }
    const timer = window.setInterval(readStream, 3000)
    document.addEventListener('visibilitychange', readStream)
    void readStream()
    return () => {
      active = false
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', readStream)
    }
  }, [streaming, refresh])

  useEffect(() => {
    document.documentElement.dataset.reduceMotion = data?.settings.reduce_motion ? 'true' : 'false'
  }, [data?.settings.reduce_motion])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('europortfolio-display-theme', theme)
  }, [theme])

  useEffect(() => {
    document.title = `${page.label} · EuroPortfolio`
  }, [page])

  async function savePreference(update: Partial<SettingsData>) {
    if (!data) return
    setSaving(true)
    try {
      await api('/settings', workspace, { method: 'PUT', body: JSON.stringify({ ...data.settings, ...update }) })
      await refresh()
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The setting could not be saved.')
    } finally {
      setSaving(false)
    }
  }

  function addTransaction() {
    if (page.id === 'transactions') window.dispatchEvent(new Event('europortfolio:new-transaction'))
    else window.location.hash = 'transactions?new=1'
  }

  const addRef = useRef(addTransaction)
  addRef.current = addTransaction
  useEffect(() => {
    const listener = () => { if (latestWorkspace.current && document.visibilityState === 'visible') addRef.current() }
    window.addEventListener('europortfolio:add', listener)
    return () => window.removeEventListener('europortfolio:add', listener)
  }, [])

  async function refreshPricesNow() {
    if (!data?.market_data?.connected) {
      window.location.hash = 'settings?section=market'
      notify('Connect a Twelve Data key to refresh prices.')
      return
    }
    try {
      const result = await api<{ cached: boolean; retry_after_s?: number; attempted?: number }>('/market-data/refresh', 'real', { method: 'POST' })
      await refresh()
      notify(result.cached && result.retry_after_s
        ? `Prices are current. Next update in ${Math.ceil(result.retry_after_s / 60)} min.`
        : `Prices updated${result.attempted ? ` (${result.attempted} quote${result.attempted === 1 ? '' : 's'})` : ''}.`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Prices could not be refreshed.')
    }
  }

  async function undoLast() {
    try {
      await api('/transactions/undo', workspace, { method: 'POST' })
      await refresh()
      notify('Undid the last change.')
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Nothing to undo.')
    }
  }

  const commands = useMemo<Command[]>(() => {
    const list: Command[] = [
      { id: 'add', group: 'Actions', label: 'Add transaction', hint: 'N', icon: Plus, keywords: 'buy sell dividend deposit new', run: () => addRef.current() },
      { id: 'add-stock', group: 'Actions', label: 'Add stock', icon: Plus, keywords: 'buy new position', run: () => { window.location.hash = 'transactions?new=stock' } },
      { id: 'theme', group: 'Actions', label: theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme', icon: theme === 'dark' ? Sun : Moon, keywords: 'appearance mode', run: () => void savePreferenceRef.current({ theme: theme === 'dark' ? 'light' : 'dark' }) },
      { id: 'export', group: 'Actions', label: 'Export transactions as CSV', icon: Download, keywords: 'download backup', run: () => { window.location.href = apiUrl('/transactions/csv', workspace) } },
      { id: 'workspace', group: 'Actions', label: workspace === 'demo' ? 'Return to personal portfolio' : 'Open fictional demo', icon: FlaskConical, keywords: 'workspace demo real', run: () => setWorkspaceRef.current(workspace === 'demo' ? 'real' : 'demo') },
    ]
    if (workspace === 'real') list.splice(2, 0, { id: 'prices', group: 'Actions', label: 'Refresh prices now', icon: RefreshCw, keywords: 'quotes market update', run: () => void refreshPricesRef.current() })
    if (data?.can_undo) list.push({ id: 'undo', group: 'Actions', label: 'Undo last change', icon: Undo2, run: () => void undoRef.current() })
    pages.forEach((item, index) => list.push({ id: `page-${item.id}`, group: 'Pages', label: item.label, hint: String(index + 1), icon: item.icon, run: () => { window.location.hash = item.id } }))
    for (const holding of data?.holdings ?? []) {
      list.push({
        id: `holding-${holding.holding_key}`, group: 'Holdings', label: holding.ticker, hint: holding.name || holding.exchange, holding,
        keywords: `${holding.name} ${holding.exchange} ${holding.isin}`,
        run: () => { window.location.hash = `holdings?asset=${encodeURIComponent(holding.holding_key)}` },
      })
    }
    return list
  }, [data, theme, workspace])
  const savePreferenceRef = useRef(savePreference)
  savePreferenceRef.current = savePreference
  const setWorkspaceRef = useRef(setWorkspace)
  setWorkspaceRef.current = setWorkspace
  const refreshPricesRef = useRef(refreshPricesNow)
  refreshPricesRef.current = refreshPricesNow
  const undoRef = useRef(undoLast)
  undoRef.current = undoLast

  function collapseSidebar() {
    const next = !collapsed
    setCollapsed(next)
    localStorage.setItem('europortfolio-sidebar', next ? 'collapsed' : 'expanded')
  }

  const Page = page.component
  return (
    <div className={`app-shell ${collapsed ? 'sidebar-collapsed' : ''}`}>
      <a className="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault()
        document.getElementById('main-content')?.focus()
      }}>Skip to content</a>
      <Sidebar active={page.id} collapsed={collapsed} open={mobileOpen} onClose={() => setMobileOpen(false)}
        onCollapse={collapseSidebar} workspace={workspace} setWorkspace={setWorkspace} data={data} />
      <div className="app-content">
        <header className={scrolled ? "topbar scrolled" : "topbar"}>
          <div className="topbar-left">
            <button className="icon-button mobile-menu" type="button" onClick={() => setMobileOpen(!mobileOpen)}
              aria-label={mobileOpen ? 'Close navigation' : 'Open navigation'} aria-expanded={mobileOpen}><Menu size={21} /></button>
            <span className="topbar-context">Portfolio</span><span className="breadcrumb-separator">/</span><span className="topbar-page">{page.label}</span>
          </div>
          <div className="topbar-actions">
            <button className="search-button" type="button" onClick={() => setPalette(true)} disabled={!data} aria-label="Search and commands" title="Search (⌘K)">
              <Search size={15} aria-hidden /><span>Search</span><kbd>⌘K</kbd>
            </button>
            {workspace === 'demo' && <button className="demo-pill" type="button" onClick={() => setWorkspace('real')} aria-label="Fictional demo" title="Return to personal portfolio">
              <FlaskConical size={14} aria-hidden /><span className="demo-label">Fictional demo</span><span className="demo-label-short" aria-hidden>Demo</span><X className="demo-exit" size={12} aria-hidden />
            </button>}
            <label className="currency-control" title="Reporting currency">
              <span className="sr-only">Reporting currency</span>
              <select value={data?.settings.base_currency ?? 'EUR'} disabled={!data || saving}
                onChange={(event) => void savePreference({ base_currency: event.target.value as Currency })}>
                {CURRENCIES.map((currency) => <option key={currency}>{currency}</option>)}
              </select>
              <ChevronDown size={13} aria-hidden />
            </label>
            <button className="icon-button theme-control" type="button" disabled={!data || saving}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              onClick={() => void savePreference({ theme: theme === 'dark' ? 'light' : 'dark' })}>
              {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
            </button>
            {page.id !== 'transactions' && <button className="button topbar-add" type="button" onClick={addTransaction} disabled={!data}>
              <Plus size={17} /><span>Add transaction</span>
            </button>}
          </div>
        </header>
        <main className="main-content" id="main-content" tabIndex={-1}>
          {failure && <div className="error-banner" role="alert">
            <CircleAlert size={18} /><div><strong>Portfolio could not be loaded</strong><p>{failure}</p></div>
            <button className="button" onClick={() => void refresh().catch(() => undefined)}>Try again</button>
          </div>}
          {data
            ? <Suspense fallback={<div className="loading-view" role="status"><span className="spinner" /><p>Loading page…</p></div>}>
              <Page key={`${workspace}:${page.id}`} data={data} workspace={workspace} refresh={refresh} setWorkspace={setWorkspace} notify={notify} />
            </Suspense>
            : !failure && <div className="loading-view" role="status"><span className="spinner" /><p>Loading portfolio…</p></div>}
        </main>
      </div>
      {notice && <div className="toast" role="status"><span>{notice.message}</span>
        {notice.action && <button className="text-button toast-action" type="button" onClick={() => {
          const action = notice.action
          setNotice(null)
          void action?.run()
        }}>{notice.action.label}</button>}
        <button className="icon-button" aria-label="Dismiss message" onClick={() => setNotice(null)}><X size={16} /></button></div>}
      {palette && data && <CommandPalette commands={commands} colors={data.settings.asset_colors} onClose={() => setPalette(false)} />}
    </div>
  )
}
