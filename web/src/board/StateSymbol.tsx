import type { StateName } from '../data'
import './StateSymbol.css'

const NAMES: Record<StateName, string> = {
  backlog: 'Backlog', ready: 'Ready For Implementation', blocked: 'Blocked', in_progress: 'In Progress', product_review: 'Product Review',
  code_review: 'Code Review', qa_review: 'QA Review', ci: 'CI', release: 'Release', done: 'Done', cancelled: 'Cancelled',
}
export const nameOfState = (state: StateName) => NAMES[state]

/** How much of the circle is filled, while somebody works on it. All of it would be 12.57. */
const FILLED: Partial<Record<StateName, number>> = { in_progress: 3.14, code_review: 5.65, product_review: 7.54, qa_review: 7.54, ci: 9.42, release: 11.31 }
const INSIDE: Partial<Record<StateName, string>> = { blocked: 'M7 4v3.5M7 9.9h.01', done: 'M4.3 7.2l2 2 3.5-4', cancelled: 'M5 5l4 4M9 5l-4 4' }

/** The colour and the shape of a state. `alone`: no name stands beside it. */
export function StateSymbol({ state, alone = false }: { state: StateName, alone?: boolean }) {
  const filled = FILLED[state], inside = INSIDE[state]
  return (
    <svg className={`state-symbol ${state}`} width="14" height="14" viewBox="0 0 14 14" {...alone ? { 'role': 'img', 'aria-label': NAMES[state] } : { 'aria-hidden': true }}>
      {inside ? <><circle className="full" cx="7" cy="7" r="6.2" /><path d={inside} /></> : <circle cx="7" cy="7" r="5.5" />}
      {filled && <circle className="part" cx="7" cy="7" r="2" strokeDasharray={`${filled} 20`} transform="rotate(-90 7 7)" />}
    </svg>
  )
}
