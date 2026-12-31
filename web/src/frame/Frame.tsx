import type { ReactNode } from 'react'
import './Frame.css'

interface Props {
  sidebar: ReactNode
  /** the page: usually a `pane-head` and a `pane-body` */
  children: ReactNode
  /** the side pane, when something is opened next to the page */
  side?: ReactNode
  /** a line above everything */
  top?: ReactNode
}

export function Frame({ sidebar, children, side, top }: Props) {
  return <div className={`frame ${top ? 'with-top' : ''}`}>{top && <header className="top">{top}</header>}{sidebar}<main>{children}</main>{side}</div>
}
