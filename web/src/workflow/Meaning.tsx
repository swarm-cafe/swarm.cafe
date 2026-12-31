import { nameOfState, StateSymbol } from '../board/StateSymbol'
import { when, whole } from '../chat/time'
import type { StateName, TransitionShown, WorkflowPage } from '../data'
import type { Selected } from './Drawing'
import './Meaning.css'

/** What the selected state means, and when a ticket goes on from it to which other one. */
export function Meaning({ page, selected }: { page: WorkflowPage, selected: Selected | null }) {
  const { states, transitions, ticket, at, since } = page
  const state = states.find(({ name }) => name === selected?.state)
  if (!selected || !state) return <aside className="meaning" aria-label="What it means"><p className="muted">Select a state or an arrow to see what it means.</p></aside>
  const groups = grouped(states.map(({ name }) => name), transitions.filter(({ source }) => source === state.name))
  const isOpen = ({ targets }: Group, nth: number) => selected.target === null ? nth === 0 : targets.includes(selected.target)
  return (
    <aside className="meaning" aria-label="What it means">
      <h2><StateSymbol state={state.name} />{nameOfState(state.name)}</h2>
      <p><Text text={state.meaning} /></p>
      {at === state.name && <p className="here"><b>#{ticket} is here</b>{since && <span className="muted" title={whole(since)}> since {when(since)}</span>}</p>}
      {groups.length > 0 && <>
        <h3>Where it goes from here</h3>
        <div className="lines">
          {groups.map((group, nth) => (
            <details key={`${selected.state} ${selected.target} ${group.title}`} open={isOpen(group, nth)}>
              <summary>{group.targets.length === 1 && <StateSymbol state={group.targets[0]!} />}<span className="what">{group.title}</span>{group.transitions.length > 1 && <span className="muted">{group.transitions.length} reasons</span>}</summary>
              <ul>{group.transitions.map(one => <Transition key={one.name} its={one} />)}</ul>
            </details>
          ))}
        </div>
      </>}
    </aside>
  )
}

function Transition({ its: { title, applies, decided_by: by } }: { its: TransitionShown }) {
  return (
    <li>
      <b>{title}</b>
      <p>When <Text text={/[.!?]$/.test(applies) ? applies : `${applies}.`} /></p>
      {by === 'model' && <p>A model decides that from what was written.</p>}
    </li>
  )
}

/** What stands between two ` is a name. */
function Text({ text }: { text: string }) {
  return text.split('`').map((part, at) => at % 2 ? <code key={at}>{part}</code> : part)
}

interface Group { title: string, targets: StateName[], transitions: TransitionShown[] }

/** By the state that they lead to, the usual ones first. What leads back to where the ticket was is one group, although
 * that can be any state. */
function grouped(order: StateName[], leaving: TransitionShown[]): Group[] {
  const targets = (name: string) => leaving.filter(one => one.name === name).map(({ target }) => target)
  const back = leaving.filter(({ name }) => targets(name).length > 1)
  const others = leaving.filter(one => !back.includes(one))
  const rare = (state: StateName) => Number(others.every(one => one.target !== state || one.rare))
  const groups = order.filter(state => others.some(({ target }) => target === state)).sort((one, other) => rare(one) - rare(other))
    .map(state => ({ title: state === leaving[0]!.source ? `Stays in ${nameOfState(state)}` : nameOfState(state), targets: [state], transitions: others.filter(({ target }) => target === state) }))
  if (back.length === 0) return groups
  return [{ title: 'Back to where it was', targets: [...new Set(back.map(({ target }) => target))], transitions: back.filter((one, at) => back.findIndex(({ name }) => name === one.name) === at) }, ...groups]
}
