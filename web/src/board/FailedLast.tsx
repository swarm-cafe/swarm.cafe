import { useEffect, useRef } from 'react'
import { path } from '../app/addresses'
import { when, whole } from '../chat/time'
import type { FailedLast as Failed } from '../data'
import { Icon } from '../parts/Icon'
import { All } from '../runs/Tool'
import './Ticket.css'

const WHAT = { check: 'Check', ci: 'CI', merge: 'Merge' }

/** What check, CI or the merge said when it failed, as the output of a tool in a run. A click hides it. */
export function FailedLast({ failed: { kind, at, output, all_output: allOutput, run }, project, ticket }: { failed: Failed, project: string, ticket: number }) {
  const said = useRef<HTMLPreElement>(null)
  useEffect(() => { // what went wrong is at its end
    const it = said.current!
    const toEnd = () => { it.scrollTop = it.scrollHeight }
    toEnd()
    void document.fonts.ready.then(toEnd) // its font can come later, and moves the end
  }, [output])
  return (
    <details className="tool" role="group" aria-label="What failed last" open>
      <summary><Icon name="run" /><b>{WHAT[kind]}</b><time dateTime={at} title={whole(at)}>{when(at)}</time><span className="failed">failed</span></summary>
      <pre ref={said}>{output}</pre>
      {(allOutput !== null || run) && (
        <p className="more">
          {allOutput !== null && <All run={path({ page: 'ticket', project, ticket, message: null })} line={allOutput} part="output" />}
          {run && <a href={run}>Run</a>}
        </p>
      )}
    </details>
  )
}
