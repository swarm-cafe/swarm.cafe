import { useEffect, useRef, type ReactNode } from 'react'
import { path } from '../app/addresses'
import { Markdown } from '../chat/Markdown'
import { Message } from '../chat/Message'
import type { Names } from '../chat/text'
import { Working } from '../chat/Working'
import type { FindingShown, MessageShown, TicketLine, TicketShown } from '../data'
import { SidePane } from '../frame/SidePane'
import { Avatar } from '../parts/Avatar'
import { FailedLast } from './FailedLast'
import { Finding } from './Finding'
import { History } from './History'
import { Review } from './Review'
import { nameOfState, StateSymbol } from './StateSymbol'
import './Ticket.css'

const LEVEL = { epic: 'Epic', story: 'Story', task: 'Task' }

interface Props {
  project: string
  /** Another one needs another `key`. */
  ticket: TicketShown
  names: Names
  /** the comment that the address names */
  highlighted: number | null
  onClose: () => void
  onReact?: (message: number, emoji: string) => void
  onCorrect?: (message: MessageShown) => void
  /** where you write. Without one, the page says why you can't */
  box?: ReactNode
}

/** A ticket beside its board. */
export function Ticket({ project, ticket, names, highlighted, onClose, onReact, onCorrect, box }: Props) {
  const { id, level, title, state, who, waits_for: waits, waits_for_you: yours, failed, repository, text, rules, parents, children, fixes, findings, reviews, small_fixes: byCI, history, comments, working, note } = ticket
  const body = useRef<HTMLDivElement>(null)
  const show = (message: number, block: ScrollLogicalPosition) => body.current?.querySelector(`[data-message="${message}"]`)?.scrollIntoView?.({ block })
  useEffect(() => { if (highlighted !== null) show(highlighted, 'center') }, [highlighted])
  const last = comments.at(-1)
  const own = last?.you ? last.id : null
  const known = useRef(own)
  useEffect(() => {
    if (own !== null && own !== known.current) show(own, 'nearest')
    known.current = own
  }, [own])

  const below = [level === 'epic' ? children.filter(one => one.level === 'story') : [], children.filter(one => one.level === 'task')]
  return (
    <SidePane title={LEVEL[level]} of={`#${id}`} bare wide onClose={onClose}>
      <div className="ticket-pane" ref={body}>
        {parents.length > 0 && (
          <nav className="parents" aria-label="Belongs to">
            {parents.map(({ id, title, state }) => (
              <a key={id} href={to(project, id)}><StateSymbol state={state} alone /><span className="number">#{id}</span><span className="what">{title}</span></a>
            ))}
          </nav>
        )}
        <h2>{title}</h2>
        <div className="pills">
          <span className="pill"><StateSymbol state={state} />{nameOfState(state)}</span>
          {who.map(name => <a key={name} className="pill" href={path({ page: 'employee', project, name })}><Avatar name={name} size="small" />{name}</a>)}
          {repository && <span className="pill" title="The repository it works in">{repository}</span>}
        </div>
        {waits && <p className={`waits ${yours ? 'yours' : ''}`}>{waits}</p>}
        {failed && <FailedLast failed={failed} project={project} ticket={id} />}
        {text && <Markdown text={text} project={project} names={names} />}
        {fixes.length > 0 && <Findings title="What it fixes" findings={fixes} project={project} names={names} />}
        {rules.length > 0 && (
          <Section title="Rules">
            <ol className="rules">{rules.map(({ number, text }) => <li key={number} value={number}><Markdown text={text} project={project} names={names} /></li>)}</ol>
          </Section>
        )}
        {below.map((lines, at) => lines.length > 0 && <Below key={at} title={at === 0 ? 'Stories' : 'Tasks'} lines={lines} project={project} />)}
        {findings.length > 0 && <Findings title="Findings" findings={findings} project={project} names={names} />}
        {reviews.length > 0 && (
          <Section title="Reviews"><div className="lines">{reviews.map(review => <Review key={review.id} review={review} project={project} names={names} />)}</div></Section>
        )}
        {byCI.length > 0 && (
          <Section title="Fixed by CI">
            <ul className="lines">{byCI.map((fix, at) => <li key={at}><Markdown text={fix} project={project} names={names} /></li>)}</ul>
          </Section>
        )}
        <Section title="Activity">
          <History project={project} ticket={id} names={names} history={history} comments={comments} comment={message => (
            <Message message={message} place={{ project, ticket: id }} names={names} highlighted={message.id === highlighted} onReact={onReact} onCorrect={onCorrect} />
          )} />
        </Section>
      </div>
      {working.length > 0 && <Working on={working} />}
      {box ?? (note && <p className="note">{note}</p>)}
    </SidePane>
  )
}

function Section({ title, more, children }: { title: string, more?: string, children: ReactNode }) {
  return <section aria-label={title}><h3>{title}{more && <span className="how-many">{more}</span>}</h3>{children}</section>
}

function Findings({ title, findings, project, names }: { title: string, findings: FindingShown[], project: string, names: Names }) {
  return <Section title={title}><ul className="lines">{findings.map((finding, at) => <li key={at}><Finding finding={finding} project={project} names={names} /></li>)}</ul></Section>
}

function Below({ title, lines, project }: { title: string, lines: TicketLine[], project: string }) {
  const wanted = lines.filter(({ state }) => state !== 'cancelled')
  return (
    <Section title={title} more={`${wanted.filter(({ state }) => state === 'done').length} of ${wanted.length}`}>
      <div className="lines">
        {lines.map(({ id, title, state, who }) => (
          <a key={id} href={to(project, id)}>
            <StateSymbol state={state} alone /><span className="number">#{id}</span><span className="what">{title}</span>
            {who.map(name => <Avatar key={name} name={name} size="small" />)}
          </a>
        ))}
      </div>
    </Section>
  )
}

const to = (project: string, ticket: number) => path({ page: 'ticket', project, ticket, message: null })
