import { StateSymbol } from '../board/StateSymbol'
import { nameOf } from '../chat/Message'
import { whole, dayLabel, clock, sameDay } from '../chat/time'
import type { Item as Shown } from '../data'
import { now } from '../now'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import './Item.css'

interface Props {
  item: Shown
  /** it's shown beside the list */
  opened: boolean
  /** there is more than one project, so each item says to which one it belongs */
  several: boolean
}

/** Something in Activity, which its link opens. */
export function Item({ item, opened, several }: Props) {
  const { project, kind, at, title, who, text, new: isNew, waits_for: waits, waits_for_you: yours, opens } = item
  return (
    <a className={`activity-item ${isNew ? 'new' : ''}`} href={opens} aria-current={opened ? 'true' : undefined}>
      <span className="head">
        <span className="what">{several && project !== null && `${project} · `}{title}</span>
        {isNew && <span className="dot" role="img" aria-label="new" />}
        <time dateTime={at} title={whole(at)}>{short(at)}</time>
      </span>
      {who === null ? <span className="sign">{kind === 'merged' ? <StateSymbol state="done" /> : <Icon name={kind === 'ticket' ? 'board' : 'activity'} />}</span> : <Avatar name={who} />}
      <span className="content">
        {who !== null && <b>{nameOf(who)}</b>}
        <span className="text">{text}</span>
        {waits !== null && <span className={`waits ${yours ? 'yours' : ''}`}>{waits}</span>}
        {waits === null && yours && <span className="waits yours">Waits for your answer</span>}
      </span>
    </a>
  )
}

/** The time of today, and else the day. */
function short(at: string): string {
  if (sameDay(at, now().toISOString())) return clock(at)
  const day = dayLabel(at)
  return day === 'Yesterday' ? day : new Date(at).toLocaleDateString([], { month: 'short', day: 'numeric' })
}
