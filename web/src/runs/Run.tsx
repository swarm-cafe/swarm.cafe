import { memo } from 'react'
import { path } from '../app/addresses'
import { useFollow } from '../chat/follow'
import { Markdown } from '../chat/Markdown'
import type { Names } from '../chat/text'
import { clock, long, when, whole } from '../chat/time'
import type { RunPage, SaidShown } from '../data'
import '../chat/Channel.css'
import '../frame/Frame.css'
import { useNow } from '../minute'
import { Avatar } from '../parts/Avatar'
import { modelNamed } from './model'
import './Run.css'
import { All, Tool } from './Tool'

const MORE = 500 // so many more at a time

interface Props {
  page: RunPage
  names: Names
  /** So many texts and tools should be there. */
  onMore: (count: number) => void
}

/** What an agent said and did. It follows the end until you scroll up. */
export function Run({ page, names, onMore }: Props) {
  const { project, who, employee, its, goes_on: goesOn, said, more, most, note } = page
  const { list, onScroll, toEnd, missed } = useFollow(said[0]?.line, JSON.stringify(said.at(-1)), false, page)
  const model = modelNamed(page)
  const { ticket } = its
  return (
    <>
      <header className="pane-head run-head">
        {employee && <Avatar name={who} size="medium" />}
        <div className="title">
          {employee && project !== null ? <a href={path({ page: 'employee', project, name: who })}>{who}</a> : who}
          <span className="of">{its.what}{ticket && project !== null && <> <a href={path({ page: 'ticket', project, ticket: ticket.id, message: null })}>#{ticket.id} {ticket.title}</a></>}</span>
        </div>
        <div className="about">{model && <span>{model}</span>}<State page={page} /></div>
      </header>
      <div className="messages">
        <div className="list said" data-testid="said" ref={list} onScroll={onScroll}>
          <div className="middle">
            {more && <button type="button" className="earlier" onClick={() => onMore(Math.max(said.length, most) + MORE)}>Show earlier ones</button>}
            {said.map(one => <Entry key={one.line} its={one} run={its.run} project={project} names={names} goesOn={goesOn} onToggle={onScroll} />)}
            {note && <p className="none">{note}</p>}
            {said.length === 0 && !note && <p className="none">{goesOn ? 'It has just begun.' : 'Nothing was said or done in it.'}</p>}
            {goesOn && <div className="goes-on" role="img" aria-label="It goes on"><span /><span /><span /></div>}
          </div>
        </div>
        {missed && <button type="button" className="missed" onClick={toEnd}>To the end ↓</button>}
      </div>
    </>
  )
}

function State({ page: { its: { started, ended, how }, goes_on: goesOn } }: { page: RunPage }) {
  if (goesOn) return <Live started={started} />
  if (!started) return null
  const failed = how === 'failed' ? 'Failed · ' : how === 'stopped' ? 'Stopped · ' : ''
  return <span title={whole(started)}>{failed}{when(started)}{ended && ` · ${long(started, ended)}`}</span>
}

function Live({ started }: { started: string | null }) {
  const now = useNow()
  return <span className="live">Live{started && ` · ${long(started, now.toISOString())}`}</span>
}

interface EntryProps { its: SaidShown, run: string, project: string | null, names: Names, goesOn: boolean, onToggle: () => void }

// everything comes again with each new line, and most of it is the same
const Entry = memo(function Entry({ its, run, project, names, goesOn, onToggle }: EntryProps) {
  const all = its.all_text !== null && <All run={run} line={its.all_text} part="text" />
  switch (its.kind) {
    case 'text': return <div className="says"><Markdown text={its.text} project={project} names={names} />{all}</div>
    case 'tool': return <Tool its={its} run={run} goesOn={goesOn} onToggle={onToggle} />
    case 'raw': return <div className="raw"><pre>{its.text}</pre>{all}</div>
    case 'end':
    case 'again': return <p className="ends">{its.text}{its.at && <time dateTime={its.at} title={whole(its.at)}> · {clock(its.at)}</time>}</p>
  }
}, (before, after) => before.run === after.run && before.goesOn === after.goesOn && before.onToggle === after.onToggle
  && JSON.stringify([before.its, before.names]) === JSON.stringify([after.its, after.names]))
