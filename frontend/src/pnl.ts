import { chartNumber } from './format'
import type { PortfolioPnL } from './types'

export function pnlWaterfall(pnl: PortfolioPnL) {
  const steps = [
    { id: 'assets', label: 'Prices', detail: 'Asset price P&L', amount: pnl.asset_pnl },
    { id: 'dividends', label: 'Dividends', detail: 'Dividends after withholding', amount: pnl.dividends },
    { id: 'fees', label: 'Fees', detail: 'Transaction and other fees', amount: pnl.fees === null ? null : `-${pnl.fees}` },
    { id: 'net', label: 'Net P&L', detail: 'Price gains, dividends and fees', amount: pnl.net_pnl_before_fx, total: true },
    { id: 'currency', label: 'Currency', detail: 'Currency impact, including cash', amount: pnl.currency_pnl },
    { id: 'after_fx', label: 'After FX P&L', detail: 'Net portfolio P&L including currency movements', amount: pnl.net_pnl, total: true },
  ]
  if (steps.some((step) => chartNumber(step.amount) === null)) return []

  let running = 0
  return steps.map((step) => {
    const change = Number(step.amount)
    const start = step.total ? 0 : running
    const end = start + change
    running = end
    return { ...step, change, bounds: [Math.min(start, end), Math.max(start, end)] as [number, number] }
  })
}
