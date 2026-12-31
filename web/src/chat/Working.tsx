import { Fragment } from 'react'
import type { WorkingOn } from '../data'
import './Channel.css'

/** Who is working on an answer now, each with a link to the run. */
export function Working({ on }: { on: WorkingOn[] }) {
  return (
    <p className="working-on">
      {on.map(({ employee, run }, at) => (
        <Fragment key={run}>{at > 0 && (at === on.length - 1 ? ' and ' : ', ')}<a href={run}>{employee}</a></Fragment>
      ))}
      {on.length === 1 ? ' is' : ' are'} working on an answer
    </p>
  )
}
