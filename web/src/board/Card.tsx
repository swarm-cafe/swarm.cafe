import { path } from '../app/addresses'
import type { BoardPage, Card as Its } from '../data'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import './Card.css'

const FACES = 3 // so many workers have a picture on it

interface Props {
  card: Its
  /** the board that it's on */
  page: Pick<BoardPage, 'project' | 'level'>
  /** it's beside the board now */
  opened?: boolean
}

/** A ticket on the board. It opens beside it. */
export function Card({ card: { id, title, who, waits_for: waits, waits_for_you: yours, done, children, comments }, page: { project, level }, opened = false }: Props) {
  return (
    <a className="card" href={path({ page: 'board', project, level, ticket: id, message: null })} aria-current={opened || undefined} data-card={id}>
      <span className="first">
        <span className="number">#{id}</span>
        {who.length > 0 && <span className="who" title={who.join(', ')}>{who.slice(0, FACES).map(name => <Avatar key={name} name={name} size="small" />)}{who.length > FACES && <span className="others">+{who.length - FACES}</span>}</span>}
      </span>
      <span className="what">{title}</span>
      {(waits !== null || children > 0 || comments > 0) && (
        <span className="last">
          {waits !== null && <span className={`waits ${yours ? 'yours' : ''}`}>{waits}</span>}
          {children > 0 && <span className="part-done"><progress value={done} max={children} aria-label="Done" /><span>{done} of {children}</span></span>}
          {comments > 0 && <span className="comments" role="img" aria-label={`${comments} ${comments === 1 ? 'comment' : 'comments'}`}><Icon name="reply" />{comments}</span>}
        </span>
      )}
    </a>
  )
}
