import { useEffect, useMemo, useRef, useState } from 'react'
import { Search } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { TickerIcon } from './ui/TickerIcon'
import type { Holding } from './types'

export interface Command {
  id: string
  label: string
  hint?: string
  group: 'Pages' | 'Actions' | 'Holdings'
  icon?: LucideIcon
  holding?: Holding
  keywords?: string
  run: () => void
}

export function CommandPalette({ commands, colors, onClose }: {
  commands: Command[]
  colors?: Record<string, string>
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const list = useRef<HTMLDivElement>(null)
  const matches = useMemo(() => {
    const words = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
    return commands.filter(command => {
      const text = `${command.label} ${command.hint ?? ''} ${command.keywords ?? ''} ${command.group}`.toLocaleLowerCase()
      return words.every(word => text.includes(word))
    })
  }, [commands, query])
  const selected = Math.min(active, Math.max(0, matches.length - 1))

  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${selected}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  function run(command: Command | undefined) {
    if (!command) return
    onClose()
    command.run()
  }

  let index = -1
  const groups = (['Actions', 'Pages', 'Holdings'] as const)
    .map(group => ({ group, items: matches.filter(command => command.group === group) }))
    .filter(entry => entry.items.length)
  const ordered = groups.flatMap(entry => entry.items)

  return <div className="palette-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) onClose() }}>
    <div className="palette" role="dialog" aria-modal="true" aria-label="Search and commands">
      <label className="palette-input">
        <Search size={17} aria-hidden />
        <input autoFocus value={query} placeholder="Search pages, holdings and actions" aria-label="Search"
          onChange={event => { setQuery(event.target.value); setActive(0) }}
          onKeyDown={event => {
            if (event.key === 'ArrowDown') { event.preventDefault(); setActive(Math.min(ordered.length - 1, selected + 1)) }
            else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(Math.max(0, selected - 1)) }
            else if (event.key === 'Enter') { event.preventDefault(); run(ordered[selected]) }
            else if (event.key === 'Escape') { event.preventDefault(); onClose() }
          }} />
        <kbd>esc</kbd>
      </label>
      <div className="palette-list" ref={list} role="listbox">
        {groups.map(({ group, items }) => <div key={group} className="palette-group">
          <div className="palette-heading">{group}</div>
          {items.map(command => {
            index += 1
            const position = index
            const Icon = command.icon
            return <button key={command.id} type="button" role="option" data-index={position}
              aria-selected={position === selected} className="palette-item"
              onMouseMove={() => setActive(position)} onClick={() => run(command)}>
              {command.holding
                ? <TickerIcon ticker={command.holding.ticker} holdingKey={command.holding.holding_key} colors={colors} size={24} />
                : Icon && <span className="palette-icon"><Icon size={15} /></span>}
              <span className="palette-label">{command.label}</span>
              {command.hint && <span className="palette-hint">{command.hint}</span>}
            </button>
          })}
        </div>)}
        {!ordered.length && <p className="palette-empty">No results for “{query}”</p>}
      </div>
    </div>
  </div>
}
