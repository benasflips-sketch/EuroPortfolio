import { X } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode } from 'react'

type LedgerDialogProps = {
  title: string
  onClose: () => void
  children: ReactNode
  busy?: boolean
  wide?: boolean
}

export function LedgerDialog({ title, onClose, children, busy, wide }: LedgerDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  return (
    <dialog
      ref={dialog}
      className={wide ? 'ledger-dialog ledger-dialog-wide' : 'ledger-dialog'}
      aria-labelledby={titleId}
      onCancel={event => {
        event.preventDefault()
        if (!busy) onClose()
      }}
    >
      <div className="ledger-dialog-header">
        <h2 id={titleId}>{title}</h2>
        <button className="icon-button" type="button" onClick={onClose} disabled={busy} aria-label="Close dialog">
          <X size={18} />
        </button>
      </div>
      {children}
    </dialog>
  )
}

export function isoToday() {
  const now = new Date()
  const local = new Date(now.valueOf() - now.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 10)
}

export function saveDownload(data: string, type: string, fileName: string) {
  const file = new Blob([data], { type })
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000)
}
