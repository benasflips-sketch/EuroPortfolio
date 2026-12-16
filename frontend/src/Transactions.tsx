import { ArrowDown, ArrowDownToLine, ArrowUp, ArrowUpDown, Copy, FileUp, List, Pencil, Plus, Redo2, Search, Trash2, Undo2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api, apiUrl } from './api'
import { dateLabel, money, number } from './format'
import { isoToday, LedgerDialog } from './LedgerDialog'
import { SegmentThumb } from './SegmentThumb'
import { StockSearch } from './StockSearch'
import { QUOTE_CURRENCIES, type ListingMatch, type PageProps, type Transaction, type Workspace } from './types'
import './ledger.css'

type TransactionType = Transaction['type']
type TransactionDraft = Omit<Transaction, 'id' | 'total_value' | 'fx_date' | 'fx_source'> & {
  fx_units_per_eur: string | null
}
type DecimalField = 'quantity' | 'price' | 'amount' | 'fee' | 'tax' | 'fx_units_per_eur'
type OrderField = 'date' | 'type' | 'name' | 'broker' | 'currency' | 'quantity' | 'price' | 'total_value'
type Order = { field: OrderField; direction: 1 | -1 }
type Editor = { title: string; id?: string; stock?: boolean; draft: TransactionDraft }
type ImportRow = { row: number; transaction: Transaction | null; errors: string[]; duplicate: boolean }
type ImportResult = { rows: ImportRow[]; valid_count: number; imported_count?: number }

const TYPE_LABELS: Record<TransactionType, string> = {
  buy: 'Buy',
  sell: 'Sell',
  dividend: 'Dividend',
  deposit: 'Deposit',
  withdrawal: 'Withdrawal',
  fee: 'Trading fee',
  split: 'Stock split',
}

const IMPORT_FIELDS: { key: keyof Omit<Transaction, 'id' | 'total_value'>; label: string; aliases?: string[] }[] = [
  { key: 'date', label: 'Date', aliases: ['transaction date', 'execution date'] },
  { key: 'type', label: 'Type', aliases: ['transaction type', 'action'] },
  { key: 'currency', label: 'Currency', aliases: ['transaction currency'] },
  { key: 'name', label: 'Asset name', aliases: ['name', 'security', 'description'] },
  { key: 'ticker', label: 'Ticker', aliases: ['symbol'] },
  { key: 'isin', label: 'ISIN' },
  { key: 'exchange', label: 'Exchange', aliases: ['market'] },
  { key: 'asset_type', label: 'Asset type', aliases: ['asset class'] },
  { key: 'sector', label: 'Sector' },
  { key: 'country', label: 'Country', aliases: ['region', 'geography'] },
  { key: 'quantity', label: 'Quantity', aliases: ['shares', 'units', 'split factor'] },
  { key: 'price', label: 'Unit price', aliases: ['price', 'price per share'] },
  { key: 'amount', label: 'Gross cash amount', aliases: ['amount', 'total', 'gross', 'total transaction value'] },
  { key: 'fee', label: 'Fees', aliases: ['fee', 'commission', 'trading fees'] },
  { key: 'tax', label: 'Withholding tax', aliases: ['tax'] },
  { key: 'fx_rate', label: 'Execution FX rate', aliases: ['exchange rate', 'exchange rate at execution'] },
  { key: 'fx_date', label: 'FX effective date' },
  { key: 'fx_source', label: 'FX rate source' },
  { key: 'broker', label: 'Broker', aliases: ['account'] },
  { key: 'notes', label: 'Notes', aliases: ['memo'] },
  { key: 'status', label: 'Status' },
  { key: 'external_cash', label: 'New money or withdrawn', aliases: ['new money', 'external cash'] },
]

const BUY_FUNDING_KEY = 'europortfolio-buy-funding'

/** New purchases default to new money unless the person last chose portfolio cash. */
function buyUsesNewMoney() {
  try {
    return localStorage.getItem(BUY_FUNDING_KEY) !== 'cash'
  } catch {
    return true
  }
}

function rememberBuyFunding(newMoney: boolean) {
  try {
    localStorage.setItem(BUY_FUNDING_KEY, newMoney ? 'new' : 'cash')
  } catch {
    // The choice still applies to this purchase when storage is unavailable.
  }
}

function newEditor(currency: Transaction['currency'], stock = false): Editor {
  return {
    title: stock ? 'Add stock' : 'Add transaction',
    stock,
    draft: {
      date: isoToday(),
      type: 'buy',
      name: '',
      ticker: '',
      isin: '',
      exchange: '',
      asset_type: stock ? 'Stock' : '',
      sector: '',
      country: '',
      currency,
      quantity: null,
      price: null,
      amount: null,
      fee: null,
      tax: null,
      fx_rate: null,
      fx_units_per_eur: null,
      broker: '',
      notes: '',
      status: 'confirmed',
      external_cash: buyUsesNewMoney(),
    },
  }
}

function toDraft(transaction: Transaction): TransactionDraft {
  const { id, total_value, fx_date, fx_source, ...draft } = transaction
  void id
  void total_value
  void fx_date
  void fx_source
  return { ...draft, fx_units_per_eur: null }
}

function transactionPayload(draft: TransactionDraft) {
  const isTrade = draft.type === 'buy' || draft.type === 'sell'
  const isAsset = isTrade || draft.type === 'dividend' || draft.type === 'split'
  const foreignFx = draft.currency !== 'EUR' && draft.type !== 'split' && draft.status === 'confirmed'
  return {
    ...draft,
    name: isAsset ? draft.name.trim() : '',
    ticker: isAsset ? draft.ticker.trim().toUpperCase() : '',
    isin: isAsset ? draft.isin.trim().toUpperCase() : '',
    exchange: isAsset ? draft.exchange.trim().toUpperCase() : '',
    asset_type: isAsset ? draft.asset_type.trim() : '',
    sector: isAsset ? draft.sector.trim() : '',
    country: isAsset ? draft.country.trim() : '',
    quantity: isTrade || draft.type === 'split' ? draft.quantity : null,
    price: isTrade ? draft.price : null,
    amount: !isTrade && draft.type !== 'split' ? draft.amount : null,
    fee: isTrade || draft.type === 'dividend' ? draft.fee : null,
    tax: draft.type === 'dividend' ? draft.tax : null,
    external_cash: isTrade && draft.external_cash,
    fx_rate: foreignFx && draft.fx_units_per_eur === null ? draft.fx_rate : null,
    fx_units_per_eur: foreignFx ? draft.fx_units_per_eur : null,
    status: draft.type === 'dividend' ? draft.status : 'confirmed',
  }
}

function csvColumns(csv: string) {
  const text = csv.replace(/^\uFEFF/, '')
  let quoted = false
  let column = ''
  const columns: string[] = []
  for (let index = 0; index < text.length; index += 1) {
    const letter = text[index]
    if (letter === '"') {
      if (quoted && text[index + 1] === '"') {
        column += '"'
        index += 1
      } else {
        quoted = !quoted
      }
    } else if (!quoted && letter === ',') {
      columns.push(column.trim())
      column = ''
    } else if (!quoted && (letter === '\r' || letter === '\n')) {
      break
    } else {
      column += letter
    }
  }
  columns.push(column.trim())
  if (quoted || columns.length < 2 || columns.some(value => !value) || new Set(columns).size !== columns.length) {
    throw new Error('Use a comma-separated CSV with unique column names in its first row.')
  }
  return columns
}

function defaultMapping(columns: string[]) {
  const normalize = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, '')
  return Object.fromEntries(IMPORT_FIELDS.flatMap(({ key, label, aliases = [] }) => {
    const candidates = [key, label, ...aliases].map(normalize)
    const match = columns.find(value => candidates.includes(normalize(value)))
    return match ? [[key, match]] : []
  }))
}

function executionRateHint(draft: TransactionDraft, existing: Transaction | undefined, settings: PageProps['data']['settings']) {
  const unit = draft.currency === 'GBX' ? 'British pence (GBX)' : draft.currency
  const instruction = draft.currency === 'USD' ? 'For example, enter 1.12 if €1 = $1.12.' : `Enter ${unit} per €1.`
  if (draft.fx_rate !== null) {
    const sources: Record<string, string> = { execution: 'Execution override', manual: 'Manual cache override', ecb: 'ECB reference rate', twelvedata: 'Twelve Data', demo: 'Demo rate', identity: 'Identity rate' }
    const source = sources[existing?.fx_source ?? ''] ?? 'Saved execution rate'
    const effectiveDate = existing?.fx_date ? ` · ${dateLabel(existing.fx_date, settings)}` : ''
    const pair = number(1 / Number(draft.fx_rate), settings.number_locale, 12)
    return `${instruction} Leave blank to keep ${pair} ${unit} per €1 (${source}${effectiveDate}).`
  }
  return `${instruction} Leave blank to use an available historical rate for the trade date.`
}

function TransactionFields({ draft, setDraft, existing, settings, stock, workspace, search }: {
  draft: TransactionDraft
  setDraft: (value: TransactionDraft) => void
  existing?: Transaction
  settings: PageProps['data']['settings']
  stock?: boolean
  workspace: Workspace
  search: 'available' | 'disconnected' | 'off'
}) {
  const update = <K extends keyof TransactionDraft>(key: K, value: TransactionDraft[K]) => setDraft({ ...draft, [key]: value })
  const isTrade = draft.type === 'buy' || draft.type === 'sell'
  const isDividend = draft.type === 'dividend'
  const isSplit = draft.type === 'split'
  const isAsset = isTrade || isDividend || isSplit
  const decimalInput = (key: DecimalField, label: string, required = false, hint?: string) => (
    <label className="ledger-field">
      <span>{label}{required && ' *'}</span>
      <input type="number" step="any" min={0} required={required} value={draft[key] ?? ''}
        onChange={event => update(key, event.target.value || null)} />
      {hint && <small>{hint}</small>}
    </label>
  )
  const textInput = (key: 'name' | 'ticker' | 'isin' | 'exchange' | 'asset_type' | 'sector' | 'country' | 'broker', label: string, maxLength: number) => (
    <label className="ledger-field">
      <span>{label}</span>
      <input value={draft[key]} maxLength={maxLength} onChange={event => update(key, event.target.value)} />
    </label>
  )
  const applyListing = (listing: ListingMatch) => setDraft({
    ...draft,
    ticker: listing.ticker,
    exchange: listing.exchange,
    name: listing.name || draft.name,
    currency: listing.currency,
    asset_type: listing.asset_type || draft.asset_type,
    country: listing.country || draft.country,
    ...(listing.currency === draft.currency ? {} : { fx_rate: null, fx_units_per_eur: null }),
  })
  return (
    <div className="ledger-fields">
      <label className="ledger-field">
        <span>Type</span>
        {stock ? <input value={TYPE_LABELS.buy} readOnly /> : (
          <select value={draft.type} onChange={event => {
            const type = event.target.value as TransactionType
            const external_cash = type === draft.type ? draft.external_cash : type === 'buy' && buyUsesNewMoney()
            setDraft({ ...draft, type, status: 'confirmed', external_cash })
          }}>
            {Object.entries(TYPE_LABELS).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
          </select>
        )}
      </label>
      <label className="ledger-field">
        <span>Transaction date *</span>
        <input type="date" value={draft.date} required max={isDividend && draft.status === 'estimated' ? undefined : isoToday()}
          onChange={event => setDraft({ ...draft, date: event.target.value, fx_rate: null, fx_units_per_eur: null })} />
      </label>
      {isAsset && search === 'available' && <StockSearch workspace={workspace} onSelect={applyListing} />}
      {isAsset && search === 'disconnected' && (
        <p className="ledger-help ledger-field-wide">
          To search stocks by name and track their prices, <a href="#settings">connect Twelve Data in Settings</a>.
        </p>
      )}
      {isAsset && (
        <>
          {textInput('ticker', 'Ticker', 32)}
          {textInput('exchange', 'Exchange', 32)}
          {textInput('name', 'Asset name', 200)}
          {textInput('isin', 'ISIN', 32)}
          <small className="ledger-help ledger-field-wide">Enter a ticker or ISIN. For automatic quotes, use the ticker and its exchange code, such as XNAS or XETR.</small>
        </>
      )}
      <label className="ledger-field">
        <span>Currency</span>
        <select value={draft.currency} onChange={event => setDraft({ ...draft, currency: event.target.value as Transaction['currency'], fx_rate: null, fx_units_per_eur: null })}>
          {QUOTE_CURRENCIES.map(currency => <option key={currency} value={currency}>{currency === 'GBX' ? 'GBX (British pence)' : currency}</option>)}
        </select>
        {draft.currency === 'GBX' && !isSplit && <small>Enter prices and amounts in pence. For example, enter 120 for £1.20.</small>}
      </label>
      {isDividend && (
        <label className="ledger-field">
          <span>Status</span>
          <select value={draft.status} onChange={event => update('status', event.target.value as Transaction['status'])}>
            <option value="confirmed">Confirmed</option>
            <option value="estimated">Estimated</option>
          </select>
        </label>
      )}
      {isTrade && (
        <div className="ledger-field ledger-field-wide">
          <span id="cash-flow-label">{draft.type === 'buy' ? 'Paid with' : 'Proceeds'}</span>
          <div className="small-segment ledger-segment" role="group" aria-labelledby="cash-flow-label">
            <SegmentThumb />
            <button type="button" aria-pressed={draft.type === 'buy' ? draft.external_cash : !draft.external_cash}
              onClick={() => update('external_cash', draft.type === 'buy')}>
              {draft.type === 'buy' ? 'New money' : 'Keep as cash'}
            </button>
            <button type="button" aria-pressed={draft.type === 'buy' ? !draft.external_cash : draft.external_cash}
              onClick={() => update('external_cash', draft.type !== 'buy')}>
              {draft.type === 'buy' ? 'Cash in the portfolio' : 'Withdraw'}
            </button>
          </div>
          <small>{draft.type === 'buy'
            ? draft.external_cash
              ? 'Records a deposit for the purchase cost, so your cash balance stays the same.'
              : 'Takes the purchase cost from your cash balance.'
            : draft.external_cash
              ? 'Records a withdrawal of the proceeds, so your cash balance stays the same.'
              : 'Adds the proceeds to your cash balance.'}</small>
        </div>
      )}
      {isTrade && decimalInput('quantity', 'Quantity', true)}
      {isTrade && decimalInput('price', 'Price per share', true)}
      {isSplit && decimalInput('quantity', 'Split factor', true, 'Enter 2 for a 2-for-1 split or 0.5 for a 1-for-2 reverse split.')}
      {!isTrade && !isSplit && decimalInput('amount', isDividend ? 'Gross dividend' : 'Cash amount', true)}
      {(isTrade || isDividend) && decimalInput('fee', 'Trading fees')}
      {isDividend && decimalInput('tax', 'Withholding tax')}
      {draft.currency !== 'EUR' && draft.status !== 'estimated' && !isSplit &&
        decimalInput('fx_units_per_eur', `Execution FX rate (EUR/${draft.currency})`, false, executionRateHint(draft, existing, settings))}
      {textInput('broker', 'Broker', 200)}
      {isAsset && (
        <details className="ledger-field-wide ledger-asset-details">
          <summary>Asset classification</summary>
          <div className="ledger-fields">
            {textInput('asset_type', 'Asset type', 200)}
            {textInput('sector', 'Sector', 200)}
            {textInput('country', 'Country or region', 200)}
          </div>
        </details>
      )}
      <label className="ledger-field ledger-field-wide">
        <span>Notes</span>
        <textarea rows={2} maxLength={2000} value={draft.notes} onChange={event => update('notes', event.target.value)} />
      </label>
    </div>
  )
}

function TableHeading({ label, field, order, setOrder }: { label: string; field: OrderField; order: Order; setOrder: (field: OrderField) => void }) {
  const active = order.field === field
  const Icon = active ? order.direction === 1 ? ArrowUp : ArrowDown : ArrowUpDown
  return (
    <th scope="col" aria-sort={active ? order.direction === 1 ? 'ascending' : 'descending' : undefined}>
      <button className={active ? 'ledger-sort active' : 'ledger-sort'} type="button" onClick={() => setOrder(field)}>
        {label}<Icon size={12} aria-hidden="true" />
      </button>
    </th>
  )
}

function TransactionImport({ workspace, refresh, notify, onClose }: Pick<PageProps, 'workspace' | 'refresh' | 'notify'> & { onClose: () => void }) {
  const [csv, setCsv] = useState('')
  const [columns, setColumns] = useState<string[]>([])
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<ImportResult | null>(null)
  const [previewLimit, setPreviewLimit] = useState(100)
  const [fileName, setFileName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function loadFile(file?: File) {
    if (!file) return
    setError('')
    setPreview(null)
    setBusy(true)
    try {
      const content = await file.text()
      if (content.length > 2_000_000) throw new Error('Choose a CSV with at most 2,000,000 characters.')
      const headers = csvColumns(content)
      setColumns(headers)
      setMapping(defaultMapping(headers))
      setCsv(content)
      setFileName(file.name)
    } catch (failure) {
      setFileName('')
      setCsv('')
      setColumns([])
      setError(failure instanceof Error ? failure.message : 'Could not open this CSV.')
    } finally {
      setBusy(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const endpoint = preview ? '/transactions/import' : '/transactions/import/preview'
      const result = await api<ImportResult>(endpoint, workspace, { method: 'POST', body: JSON.stringify({ csv, mapping }) })
      if (preview) {
        const imported = result.imported_count ?? result.valid_count
        await refresh()
        notify(`Imported ${imported} transaction${imported === 1 ? '' : 's'}.`)
        onClose()
      } else {
        setPreviewLimit(100)
        setPreview(result)
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not process this import.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <LedgerDialog title={preview ? 'Review CSV import' : 'Import transactions'} wide onClose={onClose} busy={busy}>
      <form className="ledger-dialog-form" onSubmit={submit}>
        <div className="ledger-dialog-body">
          {!preview ? (
            <>
              <label className="ledger-field">
                <span>Transaction CSV</span>
                <input type="file" accept=".csv,text/csv" onChange={event => void loadFile(event.target.files?.[0])} disabled={busy} />
                <small>Use comma-separated values, YYYY-MM-DD dates, and a decimal point in amounts. For GBP use pounds, and for GBX use pence. Enter execution FX in EUR per unit.</small>
              </label>
              {!!columns.length && (
                <fieldset className="ledger-mapping">
                  <legend>Map the columns in {fileName}</legend>
                  <div className="ledger-fields">
                    {IMPORT_FIELDS.map(({ key, label }) => (
                      <label key={key} className="ledger-field">
                        <span>{label}</span>
                        <select value={mapping[key] ?? ''} required={key === 'date' || key === 'type'} onChange={event => {
                          const next = { ...mapping }
                          if (event.target.value) next[key] = event.target.value
                          else delete next[key]
                          setMapping(next)
                        }}>
                          <option value="">Skip column</option>
                          {columns.map(column => <option key={column}>{column}</option>)}
                        </select>
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
            </>
          ) : (
            <>
              <p className="ledger-help">{preview.valid_count} of {preview.rows.length} rows are ready to import. Rows with errors or duplicates will be skipped.</p>
              <div className="table-scroll ledger-preview-table">
                <table className="data-table">
                  <thead><tr><th>Row</th><th>Date</th><th>Transaction</th><th>Status</th></tr></thead>
                  <tbody>
                    {preview.rows.slice(0, previewLimit).map(row => (
                      <tr key={row.row}>
                        <td>{row.row}</td>
                        <td>{row.transaction?.date ?? '—'}</td>
                        <td>{row.transaction ? [TYPE_LABELS[row.transaction.type], row.transaction.ticker].filter(Boolean).join(' · ') : '—'}</td>
                        <td>
                          {row.errors.length ? <span className="negative">{row.errors.join(' · ')}</span>
                            : row.duplicate ? <span className="muted">Duplicate</span>
                              : <span className="positive">Ready</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {preview.rows.length > previewLimit && (
                <button className="button compact ledger-more" type="button" onClick={() => setPreviewLimit(limit => limit + 100)}>
                  Show more rows
                </button>
              )}
            </>
          )}
          {error && <p className="ledger-error" role="alert">{error}</p>}
        </div>
        <div className="ledger-dialog-footer">
          <button className="button" type="button" disabled={busy} onClick={preview ? () => setPreview(null) : onClose}>
            {preview ? 'Back to mapping' : 'Cancel'}
          </button>
          <button className="button primary" type="submit" disabled={busy || !csv || preview?.valid_count === 0}>
            {busy ? 'Working…' : preview ? `Import ${preview.valid_count} ${preview.valid_count === 1 ? 'row' : 'rows'}` : 'Preview import'}
          </button>
        </div>
      </form>
    </LedgerDialog>
  )
}

export function Transactions({ data, workspace, refresh, notify }: PageProps) {
  const [query, setQuery] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [currencyFilter, setCurrencyFilter] = useState('')
  const [brokerFilter, setBrokerFilter] = useState('')
  const [order, setOrder] = useState<Order>({ field: 'date', direction: -1 })
  const [rowLimit, setRowLimit] = useState(100)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [deleting, setDeleting] = useState<Transaction | null>(null)
  const [importing, setImporting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { settings, transactions } = data
  const locale = settings.number_locale
  const holdingsRef = useRef(data.holdings)
  holdingsRef.current = data.holdings

  useEffect(() => {
    function openNew() {
      setError('')
      setEditor(newEditor(settings.base_currency))
    }

    function consumeAction() {
      const [route, queryString] = window.location.hash.split('?')
      const params = new URLSearchParams(queryString)
      const action = params.get('new')
      if (route !== '#transactions' || !action || !['1', 'stock', 'buy', 'sell'].includes(action)) return
      setError('')
      const editor = newEditor(settings.base_currency, action === 'stock')
      const type = action === 'buy' || action === 'sell' ? action : params.get('type')
      if (type && ['buy', 'sell', 'dividend', 'deposit', 'withdrawal', 'fee', 'split'].includes(type)) {
        editor.draft.type = type as Transaction['type']
      }
      // "Buy more" and "Sell" from Holdings arrive with the listing already chosen.
      const holding = holdingsRef.current.find(item => item.holding_key === params.get('asset'))
      if (holding) {
        Object.assign(editor.draft, {
          ticker: holding.ticker, exchange: holding.exchange, name: holding.name, isin: holding.isin,
          currency: holding.currency, asset_type: holding.asset_type, sector: holding.sector, country: holding.country,
        })
        if (type === 'sell') editor.draft.external_cash = false
        editor.title = type === 'sell' ? `Sell ${holding.ticker}` : type === 'dividend' ? `${holding.ticker} dividend` : `Buy more ${holding.ticker}`
      } else if (type === 'dividend') {
        editor.title = 'Record dividend'
      }
      setEditor(editor)
      window.history.replaceState(window.history.state, '', route)
    }

    consumeAction()
    window.addEventListener('europortfolio:new-transaction', openNew)
    window.addEventListener('hashchange', consumeAction)
    return () => {
      window.removeEventListener('europortfolio:new-transaction', openNew)
      window.removeEventListener('hashchange', consumeAction)
    }
  }, [settings.base_currency])

  const brokers = useMemo(() => [...new Set(transactions.map(item => item.broker).filter(Boolean))].sort(), [transactions])

  const visible = useMemo(() => {
    const search = query.trim().toLocaleLowerCase()
    const compareText = new Intl.Collator(locale, { sensitivity: 'base' }).compare
    return transactions.filter(transaction => (
      (!typeFilter || transaction.type === typeFilter)
      && (!currencyFilter || transaction.currency === currencyFilter)
      && (!brokerFilter || transaction.broker === brokerFilter)
      && (!search || [
        transaction.name, transaction.ticker, transaction.isin, transaction.exchange, transaction.broker,
        transaction.date, transaction.notes, TYPE_LABELS[transaction.type], transaction.status,
      ].some(value => value.toLocaleLowerCase().includes(search)))
    )).sort((a, b) => {
      if (order.field === 'quantity' || order.field === 'price' || order.field === 'total_value') {
        return order.direction * (Number(a[order.field] ?? 0) - Number(b[order.field] ?? 0))
      }
      if (order.field === 'name') return order.direction * compareText(a.name || a.ticker, b.name || b.ticker)
      return order.direction * compareText(a[order.field], b[order.field])
    })
  }, [brokerFilter, currencyFilter, locale, order, query, transactions, typeFilter])

  function sortBy(field: OrderField) {
    setOrder(current => ({ field, direction: current.field === field && current.direction === 1 ? -1 : 1 }))
  }

  async function change(path: string, method: string, message: string, payload?: object) {
    setBusy(true)
    setError('')
    try {
      await api(path, workspace, { method, body: payload ? JSON.stringify(payload) : undefined })
      await refresh()
      setEditor(null)
      setDeleting(null)
      notify(message)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update transactions.')
    } finally {
      setBusy(false)
    }
  }

  function edit(transaction: Transaction, duplicate = false) {
    setError('')
    setEditor({ title: duplicate ? 'Duplicate transaction' : 'Edit transaction', id: duplicate ? undefined : transaction.id, draft: toDraft(transaction) })
  }

  function add() {
    setError('')
    setEditor(newEditor(settings.base_currency))
  }

  function close() {
    setError('')
    setEditor(null)
    setDeleting(null)
  }

  const filtersActive = Boolean(query || typeFilter || currencyFilter || brokerFilter)

  return (
    <div className="ledger-page">
      <header className="page-header ledger-page-header">
        <div><h1>Transactions</h1><p>Review and manage your portfolio activity.</p></div>
        <div className="ledger-actions">
          <a className="button" href={apiUrl('/transactions/csv', workspace)} download="europortfolio-transactions.csv">
            <ArrowDownToLine size={16} /> Export CSV
          </a>
          <button className="button" type="button" onClick={() => setImporting(true)}><FileUp size={16} /> Import CSV</button>
          <button className="button primary" type="button" onClick={add}><Plus size={17} /> Add transaction</button>
        </div>
      </header>

      <section className="panel ledger-table-panel" aria-label="Transaction history">
        <div className="ledger-toolbar">
          <label className="ledger-search">
            <Search size={16} aria-hidden="true" />
            <input type="search" aria-label="Search transactions" placeholder="Search transactions…" value={query} onChange={event => setQuery(event.target.value)} />
          </label>
          <select aria-label="Filter by transaction type" value={typeFilter} onChange={event => setTypeFilter(event.target.value)}>
            <option value="">All types</option>
            {Object.entries(TYPE_LABELS).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
          </select>
          <select aria-label="Filter by currency" value={currencyFilter} onChange={event => setCurrencyFilter(event.target.value)}>
            <option value="">All currencies</option>
            {QUOTE_CURRENCIES.map(currency => <option key={currency} value={currency}>{currency === 'GBX' ? 'GBX (British pence)' : currency}</option>)}
          </select>
          <select aria-label="Filter by broker" value={brokerFilter} onChange={event => setBrokerFilter(event.target.value)}>
            <option value="">All brokers</option>
            {brokers.map(broker => <option key={broker}>{broker}</option>)}
          </select>
          <div className="ledger-history-actions">
            <button type="button" className="icon-button" disabled={busy || !data.can_undo} aria-label="Undo transaction change" title="Undo"
              onClick={() => void change('/transactions/undo', 'POST', 'Undid transaction change.')}><Undo2 size={17} /></button>
            <button type="button" className="icon-button" disabled={busy || !data.can_redo} aria-label="Redo transaction change" title="Redo"
              onClick={() => void change('/transactions/redo', 'POST', 'Redid transaction change.')}><Redo2 size={17} /></button>
          </div>
        </div>
        {error && !editor && !deleting && <p className="ledger-error ledger-inline-error" role="alert">{error}</p>}
        {visible.length ? (
          <div className="table-scroll">
            <table className="data-table ledger-transactions-table">
              <thead>
                <tr>
                  <TableHeading label="Date" field="date" order={order} setOrder={sortBy} />
                  <TableHeading label="Type" field="type" order={order} setOrder={sortBy} />
                  <TableHeading label="Asset" field="name" order={order} setOrder={sortBy} />
                  <TableHeading label="Quantity" field="quantity" order={order} setOrder={sortBy} />
                  <TableHeading label="Unit price" field="price" order={order} setOrder={sortBy} />
                  <TableHeading label="Cash impact" field="total_value" order={order} setOrder={sortBy} />
                  <TableHeading label="Currency" field="currency" order={order} setOrder={sortBy} />
                  <TableHeading label="Broker" field="broker" order={order} setOrder={sortBy} />
                  <th scope="col"><span className="ledger-sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {visible.slice(0, rowLimit).map(transaction => (
                  <tr key={transaction.id}>
                    <td>{dateLabel(transaction.date, settings)}</td>
                    <td><span className="ledger-type">{TYPE_LABELS[transaction.type]}</span>
                      {transaction.status === 'estimated' && <small className="ledger-cell-subtitle">Estimated</small>}
                      {transaction.external_cash && (transaction.type === 'buy' || transaction.type === 'sell') && (
                        <small className="ledger-cell-subtitle">{transaction.type === 'buy' ? 'New money' : 'Withdrawn'}</small>
                      )}
                    </td>
                    <td>
                      {transaction.ticker || transaction.name || transaction.isin ? (
                        <button className="ledger-asset-link" type="button" onClick={() => edit(transaction)}>
                          <strong>{transaction.ticker || transaction.name || transaction.isin}</strong>
                          {transaction.ticker && transaction.name && <span>{transaction.name}</span>}
                        </button>
                      ) : <span className="muted">—</span>}
                    </td>
                    <td>{transaction.type !== 'buy' && transaction.type !== 'sell' && transaction.type !== 'split' ? '—' : number(transaction.quantity, locale, 8)}</td>
                    <td>{transaction.type !== 'buy' && transaction.type !== 'sell' ? '—' : money(transaction.price, transaction.currency, locale)}</td>
                    <td>{transaction.type === 'split' ? '—' : money(transaction.total_value, transaction.currency, locale)}</td>
                    <td>{transaction.currency}</td>
                    <td>{transaction.broker || '—'}</td>
                    <td>
                      <div className="ledger-row-actions">
                        <button className="icon-button" type="button" title="Edit transaction" aria-label="Edit transaction" onClick={() => edit(transaction)}><Pencil size={14} /></button>
                        <button className="icon-button" type="button" title="Duplicate transaction" aria-label="Duplicate transaction" onClick={() => edit(transaction, true)}><Copy size={14} /></button>
                        <button className="icon-button" type="button" title="Delete transaction" aria-label="Delete transaction" onClick={() => { setError(''); setDeleting(transaction) }}><Trash2 size={14} /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state ledger-empty">
            <span className="ledger-empty-icon"><List size={23} /></span>
            <h2>{transactions.length ? 'No matching transactions' : 'No transactions yet'}</h2>
            <p>{transactions.length ? 'Try a different search or clear the filters.' : 'Add a transaction or import a CSV to start tracking your investments.'}</p>
            {filtersActive
              ? <button className="button" type="button" onClick={() => { setQuery(''); setTypeFilter(''); setCurrencyFilter(''); setBrokerFilter('') }}>Clear filters</button>
              : <button className="button primary" type="button" onClick={add}><Plus size={16} /> Record a transaction</button>}
          </div>
        )}
        {!!transactions.length && (
          <footer className="ledger-table-footer">
            <span>{Math.min(visible.length, rowLimit)} of {transactions.length} transactions</span>
            {rowLimit < visible.length && (
              <button className="button compact" type="button" onClick={() => setRowLimit(limit => limit + 100)}>Show more transactions</button>
            )}
          </footer>
        )}
      </section>

      {editor && (
        <LedgerDialog title={editor.title} onClose={close} busy={busy}>
          <form className="ledger-dialog-form" onSubmit={event => {
            event.preventDefault()
            const path = editor.id ? `/transactions/${encodeURIComponent(editor.id)}` : '/transactions'
            const payload = transactionPayload(editor.draft)
            if (!editor.id && payload.type === 'buy') rememberBuyFunding(payload.external_cash)
            const hasMarketPrice = data.prices.some(price => price.ticker === (payload.ticker || payload.isin)
              && price.exchange === payload.exchange && price.date <= data.summary.as_of)
            const message = editor.id ? 'Transaction updated.' : payload.type === 'buy' && !hasMarketPrice
              ? 'Purchase saved. Check Holdings for its market price.' : 'Transaction added.'
            void change(path, editor.id ? 'PUT' : 'POST', message, payload)
          }}>
            <div className="ledger-dialog-body">
              {editor.stock && <p className="ledger-help ledger-stock-intro">Record a stock purchase you’ve already made.</p>}
              <TransactionFields
                draft={editor.draft}
                setDraft={draft => setEditor({ ...editor, draft })}
                existing={transactions.find(transaction => transaction.id === editor.id)}
                settings={settings}
                stock={editor.stock}
                workspace={workspace}
                search={workspace !== 'real' ? 'off' : data.market_data?.connected ? 'available' : 'disconnected'}
              />
              {error && <p className="ledger-error" role="alert">{error}</p>}
            </div>
            <div className="ledger-dialog-footer">
              <button className="button" type="button" disabled={busy} onClick={close}>Cancel</button>
              <button className="button primary" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save transaction'}</button>
            </div>
          </form>
        </LedgerDialog>
      )}

      {deleting && (
        <LedgerDialog title="Delete transaction" onClose={close} busy={busy}>
          <div className="ledger-dialog-body">
            <p>Delete the {TYPE_LABELS[deleting.type].toLowerCase()} transaction for {deleting.ticker || deleting.currency} on {dateLabel(deleting.date, settings)}?</p>
            {error && <p className="ledger-error" role="alert">{error}</p>}
          </div>
          <div className="ledger-dialog-footer">
            <button className="button" type="button" disabled={busy} onClick={close}>Cancel</button>
            <button className="button ledger-danger-button" type="button" disabled={busy}
              onClick={() => void change(`/transactions/${encodeURIComponent(deleting.id)}`, 'DELETE', 'Transaction deleted. Undo is available.')}>
              {busy ? 'Deleting…' : 'Delete transaction'}
            </button>
          </div>
        </LedgerDialog>
      )}

      {importing && <TransactionImport workspace={workspace} refresh={refresh} notify={notify} onClose={() => setImporting(false)} />}
    </div>
  )
}
