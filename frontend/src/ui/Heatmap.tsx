import { useMemo, useState } from 'react'
import type { Holding } from '../types'
import { TickerIcon } from './TickerIcon'

type Rect = { x: number; y: number; w: number; h: number }
type Item = { key: string; weight: number }

/** Squarified treemap (Bruls et al.) in a unit box; returns one rectangle per item, largest first. */
export function squarify(items: Item[], box: Rect = { x: 0, y: 0, w: 1, h: 1 }): Map<string, Rect> {
  const result = new Map<string, Rect>()
  const total = items.reduce((sum, item) => sum + item.weight, 0)
  if (!total) return result
  const area = box.w * box.h
  let rest = items.map(item => ({ key: item.key, size: item.weight / total * area }))
  let free = { ...box }
  const worst = (row: number[], side: number) => {
    const sum = row.reduce((a, b) => a + b, 0)
    return Math.max(...row.map(size => Math.max(side * side * size / (sum * sum), (sum * sum) / (side * side * size))))
  }
  while (rest.length) {
    const side = Math.min(free.w, free.h)
    const row = [rest[0]]
    let index = 1
    while (index < rest.length && worst([...row, rest[index]].map(item => item.size), side) <= worst(row.map(item => item.size), side)) {
      row.push(rest[index])
      index += 1
    }
    const sum = row.reduce((a, item) => a + item.size, 0)
    const horizontal = free.w >= free.h
    const thickness = sum / side
    let offset = 0
    for (const item of row) {
      const length = item.size / thickness
      result.set(item.key, horizontal
        ? { x: free.x, y: free.y + offset, w: thickness, h: length }
        : { x: free.x + offset, y: free.y, w: length, h: thickness })
      offset += length
    }
    free = horizontal
      ? { x: free.x + thickness, y: free.y, w: free.w - thickness, h: free.h }
      : { x: free.x, y: free.y + thickness, w: free.w, h: free.h - thickness }
    rest = rest.slice(index)
  }
  return result
}

export type HeatMode = 'total' | 'today' | 'fx'

function metric(holding: Holding, mode: HeatMode) {
  const pick = mode === 'today' ? holding.day_change_pct : mode === 'fx'
    ? (holding.currency_pnl !== null && holding.gross_cost ? String(Number(holding.currency_pnl) / Number(holding.gross_cost)) : null)
    : holding.base_return_pct
  const value = pick === null || pick === undefined ? null : Number(pick)
  return Number.isFinite(value) ? value : null
}

/** Green/red tint scaled by size of move; the scale saturates at ±3% a day or ±30% over the holding period. */
function tint(value: number | null, mode: HeatMode) {
  if (value === null) return 'var(--surface)'
  const full = mode === 'today' ? 0.03 : mode === 'fx' ? 0.08 : 0.3
  const strength = Math.min(1, Math.abs(value) / full)
  const color = value >= 0 ? 'var(--positive-fill)' : 'var(--negative-fill)'
  return `color-mix(in srgb, ${color} ${Math.round(18 + strength * 62)}%, var(--panel))`
}

export function Heatmap({ holdings, colors, locale, onSelect }: {
  holdings: Holding[]
  colors?: Record<string, string>
  locale: string
  onSelect: (key: string) => void
}) {
  const [mode, setMode] = useState<HeatMode>('total')
  const valued = holdings
    .map(holding => ({ holding, weight: Math.abs(Number(holding.value ?? 0)) }))
    .filter(entry => entry.weight > 0)
    .sort((a, b) => b.weight - a.weight)
  // Lay out for a wide box (about 3:1, like the panel) so tiles stay close to square on screen.
  const rects = useMemo(() => {
    const laid = squarify(valued.map(entry => ({ key: entry.holding.holding_key, weight: entry.weight })), { x: 0, y: 0, w: 3, h: 1 })
    return new Map([...laid].map(([key, rect]) => [key, { ...rect, x: rect.x / 3, w: rect.w / 3 }]))
  }, [valued])
  const pct = new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1, signDisplay: 'exceptZero' })
  if (!valued.length) return <div className="insights-chart-empty">The heatmap appears once positions have a market value.</div>
  return <div className="heatmap-wrap">
    <div className="insights-segment heatmap-modes" role="group" aria-label="Heatmap colour">
      {([['total', 'Total return'], ['today', 'Today'], ['fx', 'Currency effect']] as const).map(([key, label]) =>
        <button key={key} type="button" aria-pressed={mode === key} onClick={() => setMode(key)}>{label}</button>)}
    </div>
    <div className="heatmap" role="list">
      {valued.map(({ holding }) => {
        const rect = rects.get(holding.holding_key)
        if (!rect) return null
        const value = metric(holding, mode)
        const small = rect.w * rect.h < 0.025
        return <button key={holding.holding_key} type="button" role="listitem" className={`heat-cell${small ? ' small' : ''}`}
          style={{ left: `${rect.x * 100}%`, top: `${rect.y * 100}%`, width: `${rect.w * 100}%`, height: `${rect.h * 100}%`, background: tint(value, mode) }}
          title={`${holding.name || holding.ticker}: ${value === null ? 'no data' : pct.format(value)}`}
          onClick={() => onSelect(holding.holding_key)}>
          {!small && <TickerIcon ticker={holding.ticker} holdingKey={holding.holding_key} colors={colors} size={22} />}
          <strong>{holding.ticker}</strong>
          <span>{value === null ? '—' : pct.format(value)}</span>
        </button>
      })}
    </div>
  </div>
}
