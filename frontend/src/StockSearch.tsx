import { Search } from 'lucide-react'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { api } from './api'
import type { ListingMatch, Workspace } from './types'

const SEARCH_DELAY_MS = 350

type SearchState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'done'; matches: ListingMatch[] }
  | { status: 'error'; message: string }

/** Finds a listing by name, ticker or ISIN so the app knows exactly which quote to track. */
export function StockSearch({ workspace, onSelect }: {
  workspace: Workspace
  onSelect: (listing: ListingMatch) => void
}) {
  const [query, setQuery] = useState('')
  const [state, setState] = useState<SearchState>({ status: 'idle' })
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const listId = useId()
  const blurTimer = useRef<number | undefined>(undefined)
  const term = query.trim()

  useEffect(() => {
    if (term.length < 2) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setState({ status: 'loading' })
      api<ListingMatch[]>(`/market-data/search?q=${encodeURIComponent(term)}`, workspace, { signal: controller.signal })
        .then(matches => {
          setState({ status: 'done', matches })
          setActive(0)
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return
          setState({ status: 'error', message: error instanceof Error ? error.message : 'Search failed.' })
        })
    }, SEARCH_DELAY_MS)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [term, workspace])

  useEffect(() => () => window.clearTimeout(blurTimer.current), [])

  const matches = term.length >= 2 && state.status === 'done' ? state.matches : []
  const expanded = open && term.length >= 2 && state.status !== 'idle'

  function choose(listing: ListingMatch) {
    onSelect(listing)
    setQuery(`${listing.name || listing.ticker} · ${listing.ticker}`)
    setOpen(false)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!matches.length) return
      event.preventDefault()
      setOpen(true)
      setActive(index => (index + (event.key === 'ArrowDown' ? 1 : matches.length - 1)) % matches.length)
    } else if (event.key === 'Enter') {
      // Never submit the transaction form from the search box.
      event.preventDefault()
      if (expanded && matches[active]) choose(matches[active])
    } else if (event.key === 'Escape' && expanded) {
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
    }
  }

  return (
    <div className="ledger-field ledger-field-wide stock-search">
      <label htmlFor={`${listId}-input`}>Find stock or ETF</label>
      <div className="stock-search-box">
        <Search size={15} aria-hidden />
        <input id={`${listId}-input`} type="search" role="combobox" autoComplete="off" spellCheck={false}
          placeholder="Company name, ticker or ISIN — e.g. Nvidia" maxLength={64} value={query}
          aria-expanded={expanded} aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={expanded && matches[active] ? `${listId}-${active}` : undefined}
          onChange={event => { setQuery(event.target.value); setOpen(true) }}
          onFocus={() => setOpen(true)}
          onBlur={() => { blurTimer.current = window.setTimeout(() => setOpen(false), 150) }}
          onKeyDown={onKeyDown} />
        {expanded && (
        <ul className="stock-search-results" id={listId} role="listbox" aria-label="Matching listings">
          {state.status === 'loading' && <li className="stock-search-note" role="presentation">Searching…</li>}
          {state.status === 'error' && <li className="stock-search-note" role="presentation">{state.message}</li>}
          {state.status === 'done' && !matches.length && (
            <li className="stock-search-note" role="presentation">No trackable listings found. Enter the details manually below.</li>
          )}
          {matches.map((listing, index) => (
            <li key={`${listing.ticker}:${listing.exchange}`} id={`${listId}-${index}`} role="option"
              aria-selected={index === active} className={index === active ? 'active' : undefined}
              onMouseEnter={() => setActive(index)}
              onMouseDown={event => { event.preventDefault(); choose(listing) }}>
              <span className="stock-search-name">
                <strong>{listing.ticker}</strong> {listing.name}
              </span>
              <span className="stock-search-meta">
                {[listing.venue || listing.exchange, listing.currency === 'GBX' ? 'GBX (pence)' : listing.currency, listing.asset_type]
                  .filter(Boolean).join(' · ')}
              </span>
            </li>
          ))}
        </ul>
        )}
      </div>
      <small>Pick a listing to fill in the ticker, exchange, currency and name. Enter the trade details yourself.</small>
    </div>
  )
}
