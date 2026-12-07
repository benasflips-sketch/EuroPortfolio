import { chartNumber } from './format'
import type { PortfolioPnL } from './types'

export function pnlWaterfall(pnl: PortfolioPnL) {
  const steps = [
    { id: 'assets', label: 'Prices', detail: 'Asset price P&L', amount: pnl.asset_pnl },
    { id: 'currency', label: 'FX', detail: 'Currency P&L, including cash', amount: pnl.currency_pnl },
    { id: 'dividends', label: 'Dividends', detail: 'Dividends after withholding', amount: pnl.dividends },
    { id: 'fees', label: 'Fees', detail: 'Transaction and other fees', amount: pnl.fees === null ? null : `-${pnl.fees}` },
    { id: 'net', label: 'Net P&L', detail: 'Net portfolio P&L', amount: pnl.net_pnl },
  ]
  if (steps.some((step) => chartNumber(step.amount) === null)) return []

  let running = 0
  return steps.map((step) => {
    const change = Number(step.amount)
    const total = step.id === 'net'
    const start = total ? 0 : running
    const end = start + change
    running = end
    return { ...step, change, bounds: [Math.min(start, end), Math.max(start, end)] as [number, number] }
  })
}
