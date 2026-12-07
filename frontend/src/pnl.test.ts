import { describe, expect, it } from 'vitest'
import { money } from './format'
import { pnlWaterfall } from './pnl'
import type { PortfolioPnL } from './types'

const pnl: PortfolioPnL = {
  asset_pnl: '10', currency_pnl: '-20', cash_fx_pnl: '-1', realized_pnl: '3', unrealized_pnl: '-13',
  gross_pnl: '-10', fees: '2', dividends: '7', net_pnl: '-5',
}

describe('portfolio P&L waterfall', () => {
  it('floats gains and losses at their running balances, including when a step crosses zero', () => {
    expect(pnlWaterfall(pnl).map(({ bounds }) => bounds)).toEqual([[0, 10], [-10, 10], [-10, -3], [-5, -3], [-5, 0]])
  })

  it('preserves the exact source amount for readouts', () => {
    expect(pnlWaterfall({ ...pnl, fees: '0.123456789012345678' })[3].amount).toBe('-0.123456789012345678')
  })

  it('does not construct a waterfall with a missing component or substitute zero for it', () => {
    expect(pnlWaterfall({ ...pnl, currency_pnl: null })).toEqual([])
    expect(pnlWaterfall({ ...pnl, net_pnl: null })).toEqual([])
  })
})

it('formats British pence as GBX without dividing the entered quote by 100', () => {
  expect(money('123.5', 'GBX')).toMatch(/GBX.*123\.50/)
  expect(money('1.235', 'GBP')).toContain('£1.24')
})
