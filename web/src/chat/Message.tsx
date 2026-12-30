import { useState } from 'react'
import { chat, path } from '../app/addresses'
import type { MessageShown, ThreadLine } from '../data'
import { Avatar, YOU } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import { KNOWN } from './emoji'
import { EmojiPicker } from './EmojiPicker'
import { Markdown } from './Markdown'
import './Message.css'
import type { Names } from './text'
import { ago, clock, narrow, whole } from './time'

const OFFERED = KNOWN.slice(0, 3)

/** `project`: null in #help. `thread`: the number of its first message. Or it's a comment on a ticket */
type Place = { project: string | null, channel: string, thread: number } | { project: string, ticket: number }

const address = (place: Place, message: number) => 'ticket' in place ? path({ page: 'ticket', ...place, message })
  : chat(place.project, place.channel, place.thread, message === place.thread ? null : message)

interface Props {
  message: MessageShown
  place: Place
  names: Names
  /** the one before it is of the same author, right before */
  goesOn?: boolean
  /** in a channel: what its thread has. In the thread itself there is none */
  line?: ThreadLine
  /** its thread is opened beside the channel */
  opened?: boolean
  /** the address names it */
  highlighted?: boolean
  onReact?: (message: number, emoji: string) => void
  onCorrect?: (message: MessageShown) => void
}

export const nameOf = (author: string) => author === YOU ? 'You' : author

export function Message({ message, place, names, goesOn = false, line, opened = false, highlighted = false, onReact, onCorrect }: Props) {
  const { id, author, at, reactions, replaces, replaced_by: replacedBy, waits } = message
  const { project } = place
  const to = (one: number) => address(place, one)
  const marks = { goes: goesOn, opened, highlighted, you: message.tags_you, replaced: replacedBy !== null }
  return (
    <article className={['message', ...Object.entries(marks).filter(([, is]) => is).map(([name]) => name)].join(' ')} data-message={id}>
      <div className="side">{goesOn ? <time dateTime={at}>{narrow(at)}</time> : <Avatar name={author} size={'ticket' in place ? 'small' : 'large'} />}</div>
      <div className="content">
        {!goesOn && (
          <header>
            <span className="author">{nameOf(author)}</span>
            <time dateTime={at} title={whole(at)}>{clock(at)}</time>
          </header>
        )}
        <Markdown text={message.text} project={project} names={names} />
        {replacedBy !== null && <p className="about">No longer holds. See <a href={to(replacedBy)}>the corrected message</a></p>}
        {replaces !== null && <p className="about">Corrects <a href={to(replaces)}>an earlier message</a></p>}
        {waits && <p className="about">Will be read once {project} runs</p>}
        {reactions.length > 0 && (
          <div className="reactions">
            {reactions.map(({ emoji, who, you }) => (
              <button key={emoji} type="button" className={`reaction ${you ? 'mine' : ''}`} title={who.map(nameOf).join(', ')}
                disabled={you || !onReact} onClick={() => onReact?.(id, emoji)}>{emoji}<b>{who.length}</b></button>
            ))}
          </div>
        )}
        {line && line.replies > 0 && (
          <a className="replies" href={to(id)}>
            {line.who.slice(0, 4).map(who => <Avatar key={who} name={who} size="small" />)}
            <b>{line.replies} {line.replies === 1 ? 'reply' : 'replies'}</b>
            {line.unread > 0 && <span className="count">{line.unread} new</span>}
            {line.last && <span className="last">Last reply {ago(line.last)}</span>}
          </a>
        )}
      </div>
      {!waits && <Actions {...{ message, to: to(id), reply: line && to(id), onReact, onCorrect }} />}
    </article>
  )
}

type Offered = Pick<Props, 'message' | 'onReact' | 'onCorrect'> & { to: string, reply?: string }

/** What hovering a message offers. */
function Actions({ message, to, reply, onReact, onCorrect }: Offered) {
  const [picking, setPicking] = useState<'above' | 'below' | null>(null)
  const [copied, setCopied] = useState(false)
  const pick = (emoji: string) => {
    setPicking(null)
    onReact?.(message.id, emoji)
  }
  const copy = () => navigator.clipboard.writeText(location.origin + to).then(() => setCopied(true), () => {}) // it can be forbidden
  return (
    <div className={`actions ${picking ? 'open' : ''}`} onMouseLeave={() => setCopied(false)}>
      {onReact && <>
        {OFFERED.map(([, emoji]) => <button key={emoji} type="button" aria-label={`React with ${emoji}`} onClick={() => pick(emoji)}>{emoji}</button>)}
        <button type="button" title="Another reaction" aria-label="Another reaction"
          onClick={event => setPicking(event.currentTarget.getBoundingClientRect().top > innerHeight / 2 ? 'above' : 'below')}><Icon name="react" /></button>
      </>}
      {reply && <a href={reply} title="Reply in the thread" aria-label="Reply in the thread"><Icon name="reply" /></a>}
      <button type="button" title={copied ? 'Copied' : 'Copy the link'} aria-label={copied ? 'Copied' : 'Copy the link'} onClick={copy}><Icon name={copied ? 'done' : 'link'} /></button>
      {message.run && <a href={message.run} title="Show the run" aria-label="Show the run"><Icon name="run" /></a>}
      {onCorrect && message.you && message.replaced_by === null &&
        <button type="button" title="Correct" aria-label="Correct" onClick={() => onCorrect(message)}><Icon name="correct" /></button>}
      {picking && <div className={`picking ${picking}`}><EmojiPicker onPick={pick} onClose={() => setPicking(null)} /></div>}
    </div>
  )
}
