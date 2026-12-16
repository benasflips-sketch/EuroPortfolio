import type { Workspace } from './types'

export function apiUrl(path: string, workspace: Workspace) {
  const url = new URL(`/api${path}`, window.location.origin)
  url.searchParams.set('workspace', workspace)
  return `${url.pathname}${url.search}`
}

export async function api<T>(path: string, workspace: Workspace, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (typeof options.body === 'string') headers.set('Content-Type', 'application/json')
  const response = await fetch(apiUrl(path, workspace), { ...options, headers, cache: 'no-store' })
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    if (typeof payload?.detail === 'string') throw new Error(payload.detail)
    if (Array.isArray(payload?.detail)) {
      const issues: { loc?: (number | string)[]; msg?: string }[] = payload.detail
      throw new Error(issues.map(({ loc, msg }) => `${loc?.at(-1) ?? 'Field'}: ${msg ?? 'Invalid value'}`).join('. '))
    }
    throw new Error(`The request failed (${response.status}).`)
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

/** Saves a partial settings change on top of the current settings. */
export async function saveSettings<T extends object>(workspace: Workspace, current: T, update: Partial<T>) {
  await api('/settings', workspace, { method: 'PUT', body: JSON.stringify({ ...current, ...update }) })
}
