import { useCallback, useRef, useState } from 'react'
import { path } from '../app/addresses'
import { useDismiss } from '../app/dismiss'
import { StateSymbol } from '../board/StateSymbol'
import type { LevelName, WorkflowPage } from '../data'
import '../frame/Frame.css'
import { Icon } from '../parts/Icon'
import { Switch } from '../parts/Switch'
import { Drawing, type Selected } from './Drawing'
import { Meaning } from './Meaning'
import './Workflow.css'

const LEVELS: { value: LevelName, label: string }[] = [{ value: 'epic', label: 'Epic' }, { value: 'story', label: 'Story' }, { value: 'task', label: 'Task' }]

interface Props {
  /** Another level or ticket needs another `key`. */
  page: WorkflowPage
  onLevel: (level: LevelName) => void
}

export function Workflow({ page, onLevel }: Props) {
  const { level, ticket, at, tickets } = page
  // until you select something, it's the state in which the ticket is, also after that has changed
  const [chosen, setChosen] = useState<Selected | 'nothing' | null>(null)
  const selected = chosen === 'nothing' ? null : chosen ?? (at && { state: at, target: null })
  const select = (one: Selected) => setChosen(selected?.state === one.state && selected.target === one.target ? 'nothing' : one)
  return (
    <>
      <header className="pane-head workflow-head">
        <div className="title">Workflow</div><Switch options={LEVELS} value={level} onChange={onLevel} />
        {tickets.length > 0 && <TicketMenu page={page} />}
      </header>
      <div className="workflow">
        <div className="canvas">
          <ul className="legend">
            {ticket !== null && <li className="way">The way of #{ticket}</li>}
            {selected && <li className="from">From the selection</li>}
            <li className="back">Back for changes</li>
          </ul>
          <Drawing page={page} selected={selected} onSelect={select} />
        </div>
        <Meaning page={page} selected={selected} />
      </div>
    </>
  )
}

function TicketMenu({ page: { project, level, tickets, ticket } }: { page: WorkflowPage }) {
  const [open, setOpen] = useState(false)
  const all = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(all, open, close)
  const its = tickets.find(({ id }) => id === ticket)
  return (
    <div className="ticket-menu" ref={all}>
      <button type="button" className="chosen" aria-expanded={open} onClick={() => setOpen(!open)}><span>{its ? `#${its.id} ${its.title}` : 'Choose a ticket'}</span><Icon name="open" /></button>
      {open && (
        <div className="menu" onClick={close}>
          {its && <a href={path({ page: 'workflow', project, level, ticket: null })}><span className="what">No ticket</span></a>}
          {tickets.map(({ id, title, state }) => (
            <a key={id} href={path({ page: 'workflow', project, level, ticket: id })} aria-current={id === ticket ? 'true' : undefined}>
              <StateSymbol state={state} alone /><span className="number">#{id}</span><span className="what">{title}</span>{id === ticket && <Icon name="done" />}
            </a>
          ))}
        </div>
      )}
    </div>
  )
}
