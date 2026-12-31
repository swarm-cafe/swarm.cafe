import { useMemo, type KeyboardEvent } from 'react'
import { nameOfState, StateSymbol } from '../board/StateSymbol'
import type { StateName, WorkflowPage } from '../data'
import './Drawing.css'
import { area, leadsBack, PLACES, routes, sizeOf, type Arrow } from './places'

/** `target`: only its transitions to this state. Null: the state itself */
export interface Selected { state: StateName, target: StateName | null }

interface Props {
  page: WorkflowPage
  selected: Selected | null
  onSelect: (selected: Selected) => void
}

/** Every state, and the arrows that belong to the normal work, to the way of the ticket and to the selected state. */
export function Drawing({ page, selected, onSelect }: Props) {
  const { level, states, transitions, ticket, at, way } = page
  const { width, height } = area(level)
  const all = useMemo(() => routes(level, between(transitions)), [level, transitions])
  const usual = new Set(transitions.filter(({ rare, source }) => !rare && source !== 'blocked').map(key))
  const went = new Set(way.slice(1).map((target, before) => key({ source: way[before]!, target })))
  const shown = all.filter(one => usual.has(key(one)) || went.has(key(one)) || one.source === selected?.state)
  const importance = (one: Arrow) => went.has(key(one)) ? 2 : one.source === selected?.state ? 1 : 0
  shown.sort((one, other) => importance(one) - importance(other)) // what is drawn last is above the others
  return (
    <svg className="drawing" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="group" aria-label="The states and what leads from one to another">
      {shown.map(({ source, target, line, head }) => {
        const its = { source, target }, isSelected = source === selected?.state && target === selected.target
        const looks = ['arrow', leadsBack(level, its) && 'back', source === selected?.state && 'from', went.has(key(its)) && 'way',
          isSelected && 'selected']
        return (
          <g key={key(its)} className={looks.filter(Boolean).join(' ')} data-arrow={key(its)} aria-label={`From ${nameOfState(source)} to ${nameOfState(target)}`} aria-pressed={isSelected}
            {...button(() => onSelect({ state: source, target }))}>
            <path className="reach" d={line} /><path className="line" d={line} /><path className="line head" d={head} />
          </g>
        )
      })}
      {states.map(({ name }) => {
        const place = PLACES[level][name]
        if (!place) return null
        const size = sizeOf(place), here = at === name
        const looks = ['state', way.includes(name) && 'was', here && 'here', selected?.state === name && 'selected']
        return (
          <g key={name} className={looks.filter(Boolean).join(' ')} transform={`translate(${place.x} ${place.y})`} data-state={name}
            aria-label={here ? `${nameOfState(name)}, #${ticket} is here` : nameOfState(name)} aria-pressed={selected?.state === name}
            {...button(() => onSelect({ state: name, target: null }))}>
            <rect {...size} rx="9" />
            <g transform="translate(14 13)"><StateSymbol state={name} /></g>
            <text x="38" y="25">{nameOfState(name)}</text>
            {here && <text className="ticket" x={size.width - 13} y="25" textAnchor="end">#{ticket}</text>}
          </g>
        )
      })}
    </svg>
  )
}

const key = ({ source, target }: Arrow) => `${source} ${target}`

/** One arrow stands for all transitions from one state to another. */
const between = (transitions: Arrow[]): Arrow[] => [...new Map(transitions.map(({ source, target }) => [key({ source, target }), { source, target }])).values()]

/** What makes something in a drawing a button. */
const button = (press: () => void) => ({
  role: 'button',
  tabIndex: 0,
  onClick: press,
  onKeyDown: (event: KeyboardEvent) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    press()
  },
})
