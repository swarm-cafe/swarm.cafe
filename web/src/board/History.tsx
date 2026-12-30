import { Fragment, type ReactNode } from 'react'
import { path } from '../app/addresses'
import { Markdown } from '../chat/Markdown'
import type { Names } from '../chat/text'
import { when, whole } from '../chat/time'
import type { Happened, MessageShown } from '../data'
import { Avatar, YOU } from '../parts/Avatar'
import { withCode } from '../parts/Reason'
import { All } from '../runs/Tool'
import './Ticket.css'

interface Props {
  project: string
  ticket: number
  names: Names
  history: Happened[]
  comments: MessageShown[]
  /** How a comment looks. */
  comment: (message: MessageShown) => ReactNode
}

type Entry = { at: number, its: Happened } | { at: number, message: MessageShown }

/** What happened to a ticket and what was written on it, the first one first. */
export function History({ project, ticket, names, history, comments, comment }: Props) {
  // a comment that waits hasn't happened yet for anybody else
  const said = comments.map((message): Entry => ({ at: message.waits ? Infinity : Date.parse(message.at), message }))
  const all = [...history.map((its): Entry => ({ at: Date.parse(its.at), its })), ...said].sort((one, other) => one.at === other.at ? 0 : one.at - other.at)
  return (
    <div className="history">
      {all.map((one, at) => 'its' in one ? <Line key={at} its={one.its} project={project} ticket={ticket} names={names} /> : <Fragment key={`m${one.message.id}`}>{comment(one.message)}</Fragment>)}
    </div>
  )
}

function Line({ its: { at, who, text, run, note, all_note: allNote }, project, ticket, names }: { its: Happened } & Pick<Props, 'project' | 'ticket' | 'names'>) {
  return (
    <div className="happened">
      <span className="sign">{who === null ? <span className="dot" /> : <Avatar name={who === 'You' ? YOU : who} size="small" />}</span>
      <div className="did"><p>
        {who !== null && <b>{who} </b>}<span className="text">{withCode(text, part => linked(part, project))}</span>
        {' '}<time dateTime={at} title={whole(at)}>· {when(at)}</time>{run && <>{' '}<a href={run}>Run</a></>}
      </p>
      {note !== null && <div className="noted"><Markdown text={note} project={project} names={names} />{allNote !== null && <All run={path({ page: 'ticket', project, ticket, message: null })} line={allNote} part="text" />}</div>}
      </div>
    </div>
  )
}

/** Each number of a ticket leads to it. */
export const linked = (text: string, project: string) => text.split(/((?<![\p{L}\p{N}_#/&])#[0-9]{1,15}(?![\p{L}\p{N}_]))/u).map((part, at) =>
  at % 2 === 1 ? <a key={at} href={path({ page: 'ticket', project, ticket: Number(part.slice(1)), message: null })}>{part}</a> : part)
