import { useState } from 'react'
import type { SaidShown } from '../data'
import { Icon, type IconName } from '../parts/Icon'
import './Run.css'

interface Props {
  its: SaidShown
  /** the address of its run */
  run: string
  /** the run does */
  goesOn: boolean
  /** It was opened or closed, so everything below it has moved. */
  onToggle: () => void
}

/** What the server puts in front of what a tool is used on. Any other name of a tool stands alone. */
const DOES = /^(Run|Read|Write|Edit|Find|Fetch|Search|grep) (.+)$/s

/** Of what changes or reads a file. Everything else has the one of a command. */
const ICONS: Partial<Record<string, IconName>> = { Read: 'file', Edit: 'correct', Write: 'correct' }

/** Something that an agent did. It opens to its input and output, which are only on the page then. */
export function Tool({ its: { tool, text, all_text: allText, output, all_output: allOutput, output_below: isBelow, failed }, run, goesOn, onToggle }: Props) {
  const [open, setOpen] = useState(false)
  const [, does, what] = DOES.exec(tool ?? '') ?? [null, tool, null]
  return (
    <details className="tool" onToggle={event => { setOpen(event.currentTarget.open); onToggle() }}>
      <summary><Icon name={ICONS[does ?? ''] ?? 'run'} /><b>{does}</b>{what && <code>{what}</code>}{failed && <span className="failed">failed</span>}</summary>
      {open && <>
        {text && text !== what && <pre>{does === 'Edit' || does === 'Write' ? changes(text) : text}</pre>}
        {allText !== null && <All run={run} line={allText} part="text" />}
        {output ? <pre>{output}</pre> : <p className="none">{nothing(output, isBelow, goesOn)}</p>}
        {allOutput !== null && <All run={run} line={allOutput} part="output" />}
      </>}
    </details>
  )
}

/** Why no output is here. */
const nothing = (output: string | null, isBelow: boolean, goesOn: boolean) =>
  output === '' ? 'It printed nothing.' : isBelow ? 'It has ended. Its output is in the long line further down.' : goesOn ? 'It hasn’t ended yet.' : 'It never ended.'

/** To a file with all of what is cut on the page. `run`: the address of that page, which is a run or a ticket. */
export function All({ run, line, part }: { run: string, line: number, part: 'text' | 'output' }) {
  return <a className="all" href={`/api/output?${new URLSearchParams({ run, line: `${line}`, part })}`} download>Show all of it</a>
}

const changes = (text: string) => text.split(/(?<=\n)/).map((line, at) =>
  <span key={at} className={line.startsWith('+ ') ? 'add' : line.startsWith('- ') ? 'del' : undefined}>{line}</span>)
