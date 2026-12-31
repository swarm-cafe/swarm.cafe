import { Fragment, useEffect, useRef, type ReactNode } from 'react'
import type { ChannelPage, MessageShown, ThreadLine } from '../data'
import '../frame/Frame.css'
import './Channel.css'
import { useFollow } from './follow'
import { Message } from './Message'
import type { Names } from './text'
import { dayLabel, sameDay, soon } from './time'

const TOP = 300 // pixels from the beginning at which older messages are loaded

interface Props {
  page: ChannelPage
  names: Names
  /** the message that the address names */
  highlighted: number | null
  /** Loads what is before this message. */
  onOlder: (before: number) => void
  onReact?: (message: number, emoji: string) => void
  onCorrect?: (message: MessageShown) => void
  /** where you write. Without one, the page says why you can't */
  box?: ReactNode
}

export function Channel({ page, names, highlighted, onOlder, onReact, onCorrect, box }: Props) {
  const { project, channel, threads, more, thread, note } = page
  const first = threads[0]?.first, last = threads.at(-1)?.first
  const { list, onScroll, toEnd, show, missed } = useFollow(first?.id, last?.id, last?.you ?? false, page)
  useEffect(() => { if (highlighted !== null) show(`[data-message="${highlighted}"]`) }, [highlighted, show])

  const asked = useRef<number | null>(null)
  const older = () => {
    if (!more || !first || asked.current === first.id) return
    asked.current = first.id
    onOlder(first.id)
  }
  const scrolled = () => {
    onScroll()
    if (list.current && list.current.scrollTop < TOP) older()
  }
  return (
    <>
      <header className="pane-head"><div className="title"># {channel}</div></header>
      <div className="messages">
        <div className="list" data-testid="messages" ref={list} onScroll={scrolled}>
          <div className="room" />
          {more
            ? <button type="button" className="older" onClick={older}>Show older messages</button>
            : <p className="begins">{first ? `This is where #${channel} begins.` : 'Nobody has written here yet.'}</p>}
          {threads.map((line, at) => {
            const before = threads[at - 1]
            return (
              <Fragment key={line.first.id}>
                {!(before && sameDay(before.first.at, line.first.at)) && <Divider>{dayLabel(line.first.at)}</Divider>}
                <Message message={line.first} place={{ project, channel, thread: line.first.id }} names={names} line={line} goesOn={goesOn(before, line)}
                  opened={thread?.first.id === line.first.id} highlighted={highlighted === line.first.id} onReact={onReact} onCorrect={onCorrect} />
              </Fragment>
            )
          })}
        </div>
        {missed && <button type="button" className="missed" onClick={toEnd}>New messages ↓</button>}
      </div>
      {box ?? (note && <p className="note">{note}</p>)}
    </>
  )
}

/** Between two days, or above what is new. */
export function Divider({ children, isNew = false }: { children: string, isNew?: boolean }) {
  return <div className={`divider ${isNew ? 'new' : ''}`} role="separator" aria-label={children}><span>{children}</span></div>
}

const goesOn = (before: ThreadLine | undefined, line: ThreadLine) =>
  before !== undefined && line.replies === 0 && before.replies === 0 && before.first.author === line.first.author && soon(before.first.at, line.first.at)
