import { useId, type ReactNode } from 'react'
import { chat } from '../app/addresses'
import { StateSymbol } from '../board/StateSymbol'
import { long, when, whole } from '../chat/time'
import type { EmployeePage, RunShown } from '../data'
import { useNow } from '../minute'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import './Employee.css'
import { modelNamed } from './model'

const LEVEL = { epic: 'Epic', story: 'Story', task: 'Task' }

/** Who somebody in the team is, and what it does. */
export function Employee({ page }: { page: EmployeePage }) {
  const { project, name, role, does, channels, now: going, before, note } = page
  const about = [role.toLowerCase() === name.toLowerCase() ? null : role, does, modelNamed(page)]
  return (
    <div className="employee">
      <div className="middle">
        <header><Avatar name={name} size="huge" /><div><h1>{name}</h1><p>{about.filter(Boolean).join(' · ')}</p></div></header>
        {note && <p className="gone">{note}</p>}
        <Part title="Now">
          {going.length === 0 ? <p className="none">Nothing right now.</p> : <div className="lines">{going.map(its => <Going key={its.run} its={its} />)}</div>}
        </Part>
        {channels.length > 0 && <Part title="Channels"><div className="channels">{channels.map(one => <a key={one} href={chat(project, one)}># {one}</a>)}</div></Part>}
        {before.length > 0 && <Part title="Before"><div className="lines">{before.map(its => <Before key={its.run} its={its} />)}</div></Part>}
      </div>
    </div>
  )
}

function Part({ title, children }: { title: string, children: ReactNode }) {
  const id = useId()
  return <section aria-labelledby={id}><h2 id={id}>{title}</h2>{children}</section>
}

function Going({ its: { run, what, ticket, started } }: { its: RunShown }) {
  const now = useNow()
  const since = started && `for ${long(started, now.toISOString())}`
  return (
    <a className="going" href={run}>
      <span className="pulse" />
      <span className="what"><b>{ticket ? ticket.title : sentence(what)}</b><small>{[ticket && `${LEVEL[ticket.level]} #${ticket.id}`, since].filter(Boolean).join(' · ')}</small></span>
      <span className="watch">Watch</span>
    </a>
  )
}

function Before({ its: { run, what, ticket, started, ended, how } }: { its: RunShown }) {
  const took = started && ended && long(started, ended)
  return (
    <a className="before" href={run}>
      {ticket ? <StateSymbol state={ticket.state} /> : <Icon name="reply" />}
      <span className="what">{ticket ? `#${ticket.id} ${ticket.title}` : sentence(what)}</span>
      <span className="when" title={started ? whole(started) : undefined}>{[how === 'finished' ? null : how, started && when(started), took].filter(Boolean).join(' · ')}</span>
    </a>
  )
}

const sentence = (text: string) => text.replace(/^./u, first => first.toUpperCase())
