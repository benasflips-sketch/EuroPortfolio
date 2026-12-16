import type { ReactNode } from 'react'
import { chartNumber, percent, signedClass } from './format'
import type { DecimalValue } from './types'

/** A small "▲ 12.34%" line, coloured by sign, under a neutral amount. */
export function ChangeNote({ rate, locale, children }: { rate: DecimalValue; locale: string; children?: ReactNode }) {
  const numeric = chartNumber(rate)
  if (numeric === null) return children ? <>{children}</> : null
  const arrow = numeric > 0 ? '▲' : numeric < 0 ? '▼' : ''
  return <>
    <span className={signedClass(rate)}>{arrow} {percent(Math.abs(numeric), locale)}</span>
    {children && <> {children}</>}
  </>
}
