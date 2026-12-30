import { Markdown } from '../chat/Markdown'
import type { Names } from '../chat/text'
import type { FindingShown } from '../data'
import { linked } from './History'
import './Ticket.css'

/** What is wrong, where, what would fix it, and how it stands. */
export function Finding({ finding: { what, place, fix, how, is_open: isOpen }, project, names }: { finding: FindingShown, project: string, names: Names }) {
  return <>
    <Markdown text={what} project={project} names={names} />
    <p className="place">{place}</p>
    <Markdown text={fix} project={project} names={names} />
    {how && <p className={`stands ${isOpen ? 'open' : ''}`}>{linked(how, project)}</p>}
  </>
}
