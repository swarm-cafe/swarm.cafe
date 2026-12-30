import type { ReactNode } from 'react'
import { chat } from '../app/addresses'
import { Markdown } from '../chat/Markdown'
import { Message } from '../chat/Message'
import type { Names } from '../chat/text'
import { long } from '../chat/time'
import type { ImportPage, ImportStep } from '../data'
import { useNow } from '../minute'
import { Icon } from '../parts/Icon'
import { Reason } from '../parts/Reason'
import './Projects.css'

const AGENT = 2 // in this step an agent works

interface Props {
  page: ImportPage
  /** those in #help */
  names: Names
  /** where you answer its question */
  box?: ReactNode
}

/** How far a project is that you've added, or what became of it. */
export function Importing({ page: { project, steps, question, failed, run, since }, names, box }: Props) {
  const now = useNow()
  const ready = steps.every(({ state }) => state === 'done')
  const title = ready ? `${project} is ready` : failed !== null ? `Importing ${project} failed` : `Importing ${project}`
  return (
    <div className="adding">
      <div className="middle">
        <header className="importing-head"><h1>{title}</h1>{since && <span>{long(since, now.toISOString())}</span>}</header>
        <ol className="lines">{steps.map((step, at) => <Step key={at} its={step} run={at === AGENT ? run : null} />)}</ol>
        {failed !== null && <div className="why-not" role="alert"><Markdown text={failed} project={null} names={names} /></div>}
        {question && <>
          <h2>It needs your answer</h2>
          <div className="asks"><Message message={question} place={{ project: null, channel: 'help', thread: question.id }} names={names} /></div>
          {box}
        </>}
        {ready && <a className="open" href={chat(project, 'general')}>Open {project}</a>}
        {!ready && failed === null && !question && <p className="leaves">You can close this page. <a href={chat(null, 'help')}>#help</a> tells you when {project} is ready.</p>}
      </div>
    </div>
  )
}

const SAID = { done: 'Done', now: 'Now', later: 'Later', failed: 'Failed' }

function Step({ its: { what, detail, state }, run }: { its: ImportStep, run: string | null }) {
  return (
    <li className={`step ${state}`} aria-current={state === 'now' ? 'step' : undefined}>
      <span className="sign" role="img" aria-label={SAID[state]}>{state === 'done' ? <Icon name="done" /> : state === 'failed' ? '!' : null}</span>
      <span className="what"><b>{what}</b>{detail && <small><Reason text={detail} /></small>}</span>
      {run && <a href={run}>{state === 'now' ? 'Watch' : 'See what it did'}</a>}
    </li>
  )
}
