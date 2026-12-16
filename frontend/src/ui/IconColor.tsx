import { useEffect, useRef, useState } from 'react'
import { Check, RotateCcw } from 'lucide-react'
import { saveSettings } from '../api'
import type { SettingsData, Workspace } from '../types'
import { autoColor, TickerIcon } from './TickerIcon'

const SWATCHES = ['#2f6fdf', '#0078d4', '#10069f', '#7a4fd6', '#b4235a', '#cc0000', '#c2410c', '#ff9900',
  '#8a5a00', '#76b900', '#0f8a6a', '#0e7490', '#3a3a3c', '#1d1d1f']

/** A ticker icon that opens a colour menu; the choice is saved in settings.asset_colors for this holding. */
export function IconColorButton({ ticker, holdingKey, settings, workspace, refresh, notify, size = 32 }: {
  ticker: string
  holdingKey: string
  settings: SettingsData
  workspace: Workspace
  refresh: () => Promise<void>
  notify: (message: string) => void
  size?: number
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const wrap = useRef<HTMLSpanElement>(null)
  const current = settings.asset_colors?.[holdingKey]
  const [custom, setCustom] = useState(current ?? autoColor(ticker))

  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => { if (!wrap.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.stopPropagation(); setOpen(false) } }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape, true)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape, true)
    }
  }, [open])

  async function choose(color: string | null) {
    setBusy(true)
    const colors = { ...(settings.asset_colors ?? {}) }
    if (color) colors[holdingKey] = color
    else delete colors[holdingKey]
    try {
      await saveSettings(workspace, settings, { asset_colors: colors })
      await refresh()
      setOpen(false)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The colour could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  return <span className="icon-color" ref={wrap}>
    <button type="button" className="icon-color-button" aria-haspopup="dialog" aria-expanded={open}
      title={`Change ${ticker} icon colour`} aria-label={`Change ${ticker} icon colour`}
      onClick={event => { event.stopPropagation(); setOpen(!open) }}>
      <TickerIcon ticker={ticker} holdingKey={holdingKey} colors={settings.asset_colors} size={size} />
    </button>
    {open && <div className="icon-color-menu" role="dialog" aria-label={`${ticker} icon colour`} onClick={event => event.stopPropagation()}>
      <div className="icon-color-swatches">
        {SWATCHES.map(color => <button key={color} type="button" disabled={busy} style={{ background: color }}
          aria-label={`Use ${color}`} aria-pressed={current === color} onClick={() => void choose(color)}>
          {current === color && <Check size={12} aria-hidden />}
        </button>)}
      </div>
      <div className="icon-color-row">
        <label className="icon-color-custom">
          <input type="color" value={custom} disabled={busy} onChange={event => setCustom(event.target.value)} aria-label="Custom colour" />
          <span>{custom}</span>
        </label>
        <button type="button" className="button small" disabled={busy || custom === current} onClick={() => void choose(custom)}>Use</button>
      </div>
      <button type="button" className="text-button" disabled={busy || !current} onClick={() => void choose(null)}>
        <RotateCcw size={13} aria-hidden /> Automatic colour
      </button>
    </div>}
  </span>
}
