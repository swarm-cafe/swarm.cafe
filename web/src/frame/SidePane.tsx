import type { ReactNode } from 'react'
import './Frame.css'

interface Props {
  title: string
  /** what it belongs to, beside the title */
  of?: string
  /** the children scroll by themselves and go up to the edge */
  bare?: boolean
  /** for more than messages */
  wide?: boolean
  onClose: () => void
  children: ReactNode
}

/** What is opened next to a page, such as a thread or a ticket. */
export function SidePane({ title, of, bare = false, wide = false, onClose, children }: Props) {
  return (
    <aside className={`side-pane ${wide ? 'wide' : ''}`} aria-label={wide && of ? `${title} ${of}` : title}>
      <header className="pane-head">
        <div className="title">{title}{of && <span className="of">{of}</span>}</div>
        <button type="button" className="close" onClick={onClose} aria-label="Close">✕</button>
      </header>
      {bare ? children : <div className="pane-body">{children}</div>}
    </aside>
  )
}
