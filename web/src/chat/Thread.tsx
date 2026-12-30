import { Fragment, useEffect, useState, type ReactNode } from 'react'
import type { ChannelPage, MessageShown, ThreadShown } from '../data'
import { SidePane } from '../frame/SidePane'
import { Divider } from './Channel'
import './Channel.css'
import { useFollow } from './follow'
import { Message } from './Message'
import type { Names } from './text'
import { soon } from './time'
import { Working } from './Working'

interface Props {
  /** the channel that it's in */
  page: Pick<ChannelPage, 'project' | 'channel' | 'note'>
  thread: ThreadShown
  names: Names
  /** the message that the address names */
  highlighted: number | null
  onClose: () => void
  onReact?: (message: number, emoji: string) => void
  onCorrect?: (message: MessageShown) => void
  /** where you write. Without one, the page says why you can't */
  box?: ReactNode
}

export function Thread({ page: { project, channel, note }, thread, names, highlighted, onClose, onReact, onCorrect, box }: Props) {
  const { first, replies, working } = thread
  const [newFrom] = useState(thread.unread_from) // it's marked as read right away, but you want to see where to begin
  const last = replies.at(-1) ?? first
  const { list, onScroll, toEnd, show, missed } = useFollow(first.id, last.id, last.you, thread)
  const begin = highlighted ?? newFrom
  useEffect(() => { if (begin !== null) show(`[data-message="${begin}"]`) }, [begin, show])

  const shown = (message: MessageShown, before?: MessageShown) => (
    <Message message={message} place={{ project, channel, thread: first.id }} names={names} highlighted={message.id === highlighted}
      goesOn={before !== undefined && before.author === message.author && soon(before.at, message.at)} onReact={onReact} onCorrect={onCorrect} />
  )
  return (
    <SidePane title="Thread" of={`#${channel}`} bare onClose={onClose}>
      <div className="messages">
        <div className="list" ref={list} onScroll={onScroll}>
          {shown(first)}
          {replies.length > 0 && <Divider>{`${replies.length} ${replies.length === 1 ? 'reply' : 'replies'}`}</Divider>}
          {replies.map((reply, at) => (
            <Fragment key={reply.id}>
              {reply.id === newFrom && <Divider isNew>New</Divider>}
              {shown(reply, replies[at - 1])}
            </Fragment>
          ))}
        </div>
        {missed && <button type="button" className="missed" onClick={toEnd}>New messages ↓</button>}
      </div>
      {working.length > 0 && <Working on={working} />}
      {box ?? (note && <p className="note">{note}</p>)}
    </SidePane>
  )
}
