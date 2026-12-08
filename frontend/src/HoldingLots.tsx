import { dateLabel, money, number, signedClass, signedMoney, signedPercent } from './format'
import type { DecimalValue, Holding, SettingsData } from './types'

const fxSources: Record<string, string> = {
  ecb: 'ECB',
  twelvedata: 'Twelve Data',
  manual: 'Manual override',
  execution: 'Execution rate',
  stored: 'Stored execution rate',
  identity: 'Same currency',
  unit_conversion: 'Unit conversion',
  demo: 'Fictional demo',
}

export function HoldingFxRate({
  value, currency, settings, date, source, stale, unavailable = 'FX unavailable',
}: {
  value: DecimalValue
  currency: string
  settings: SettingsData
  date?: string | null
  source?: string | null
  stale?: boolean
  unavailable?: string
}) {
  if (value == null) return <span className="insights-data-status">{unavailable}</span>
  const units = `${currency} per ${settings.base_currency}`
  const provenance = [
    date ? dateLabel(date, settings) : null,
    source ? (fxSources[source] || source) : null,
  ].filter(Boolean).join(' · ')
  return (
    <span className="insights-fx-rate" title={[units, provenance, stale && 'Prior rate'].filter(Boolean).join(' · ')}>
      <span>{number(value, settings.number_locale, 8)}</span>
      <small>{units}{stale && ' · Prior rate'}</small>
      {provenance && <small>{provenance}</small>}
    </span>
  )
}

export function PositionPnlValue({ value, returnPct, settings }: {
  value: DecimalValue
  returnPct?: DecimalValue
  settings: SettingsData
}) {
  const { base_currency: base, number_locale: locale } = settings
  return (
    <span className={signedClass(value)}>
      {signedMoney(value, base, locale)}
      {returnPct != null && <small>{signedPercent(returnPct, locale)}</small>}
    </span>
  )
}

export function HoldingLots({ holding, settings }: { holding: Holding; settings: SettingsData }) {
  const { base_currency: base, number_locale: locale } = settings

  return (
    <div className="table-scroll insights-dialog-table" tabIndex={0} role="region" aria-label="Acquisition lots">
      <table className="data-table insights-table insights-lots-table">
        <thead><tr>
          <th scope="col">Acquired</th>
          <th scope="col" className="insights-pnl-column">P&amp;L</th>
          <th scope="col" className="insights-pnl-column">After FX P&amp;L</th>
          <th scope="col">Open quantity</th>
          <th scope="col">Buy price</th><th scope="col">Acquisition FX</th>
          <th scope="col">Gross cost ({base})</th><th scope="col">Current price</th>
          <th scope="col">Current FX</th><th scope="col">Value ({base})</th>
          <th scope="col">Local return</th><th scope="col">Asset P&L</th>
          <th scope="col">Currency P&L</th><th scope="col">Gross P&L</th>
          <th scope="col">Fees</th><th scope="col">Gross base return</th>
        </tr></thead>
        <tbody>
          {holding.lots.map(lot => (
            <tr key={lot.id}>
              <th scope="row">{dateLabel(lot.date, settings)}</th>
              <td className="insights-pnl-column">
                <PositionPnlValue value={lot.net_pnl_before_fx} returnPct={lot.base_return_before_fx_pct} settings={settings} />
              </td>
              <td className="insights-pnl-column">
                <PositionPnlValue value={lot.net_pnl} returnPct={lot.base_return_pct} settings={settings} />
              </td>
              <td>{number(lot.quantity, locale, 8)}</td>
              <td>{money(lot.purchase_price, lot.currency, locale, 4)}</td>
              <td>
                <HoldingFxRate value={lot.acquisition_fx_rate} currency={lot.currency} settings={settings}
                  date={lot.acquisition_fx_date} source={lot.acquisition_fx_source}
                  stale={Boolean(lot.acquisition_fx_date && lot.acquisition_fx_date < lot.date)} />
              </td>
              <td>{money(lot.gross_cost, base, locale)}</td>
              <td>{money(lot.current_price, lot.currency, locale, 4)}</td>
              <td>
                <HoldingFxRate value={lot.current_fx_rate} currency={lot.currency} settings={settings}
                  date={lot.current_fx_date} source={lot.current_fx_source} stale={lot.current_fx_stale} />
              </td>
              <td>{money(lot.value, base, locale)}</td>
              <td className={signedClass(lot.local_return_pct)}>{signedPercent(lot.local_return_pct, locale)}</td>
              <td className={signedClass(lot.asset_pnl)}>{signedMoney(lot.asset_pnl, base, locale)}</td>
              <td className={signedClass(lot.currency_pnl)}>{signedMoney(lot.currency_pnl, base, locale)}</td>
              <td className={signedClass(lot.gross_pnl)}>{signedMoney(lot.gross_pnl, base, locale)}</td>
              <td>{money(lot.fees, base, locale)}</td>
              <td className={signedClass(lot.gross_return_pct)}>{signedPercent(lot.gross_return_pct, locale)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
