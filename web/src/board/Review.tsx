import { Markdown } from '../chat/Markdown'
import type { Names } from '../chat/text'
import { when, whole } from '../chat/time'
import type { ReviewShown } from '../data'
import { Avatar } from '../parts/Avatar'
import { Finding } from './Finding'
import './Ticket.css'

/** What somebody said about a ticket's work, or what CI found in it. A click shows the findings. */
export function Review({ review: { who, at, approved, from_ci: fromCI, text, findings, run }, project, names }: { review: ReviewShown, project: string, names: Names }) {
  return (
    <details className="judged" role="group">
      <summary>
        <Avatar name={who} size="small" />
        <span className="result"><b>{who}</b> {approved ? 'approved it' : fromCI ? 'found something to fix in CI' : 'asked for changes'} <time dateTime={at} title={whole(at)}>· {when(at)}</time></span>
        {findings.length > 0 && <span className="how-many">{findings.length} {findings.length === 1 ? 'finding' : 'findings'}</span>}
      </summary>
      <div className="said">
        {text && <Markdown text={text} project={project} names={names} />}
        {findings.length > 0 && <ol>{findings.map((finding, at) => <li key={at}><Finding finding={finding} project={project} names={names} /></li>)}</ol>}
        {!text && findings.length === 0 && <p className="place">Nothing else was said.</p>}
        {run && <a className="run" href={run}>Run</a>}
      </div>
    </details>
  )
}
