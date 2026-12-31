import { useEffect, useRef, type ReactNode } from 'react'
import type { Level } from '../app/addresses'
import type { BoardPage, StateName } from '../data'
import '../frame/Frame.css'
import { Switch } from '../parts/Switch'
import './Board.css'
import { Card } from './Card'
import { nameOfState, StateSymbol } from './StateSymbol'

const MORE = 20 // so many more finished ones at a time
const LEVELS: { value: Level, label: string }[] = [{ value: 'epics', label: 'Epics' }, { value: 'stories', label: 'Stories' }, { value: 'tasks', label: 'Tasks' }]

interface Props {
  page: BoardPage
  onLevel: (level: Level) => void
  /** So many of a finished state should be there. */
  onMore: (state: 'done' | 'cancelled', count: number) => void
}

export function Board({ page, onLevel, onMore }: Props) {
  const { level, columns, empty, ticket } = page
  const opened = ticket?.id
  const board = useRef<HTMLDivElement>(null)
  useEffect(() => { // beside it is less room than before
    if (opened !== undefined) board.current?.querySelector(`[data-card="${opened}"]`)?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [opened])
  return (
    <>
      <header className="pane-head board-head"><div className="title">Board</div><Switch options={LEVELS} value={level} onChange={onLevel} /></header>
      {columns.length === 0 && <p className="no-tickets">There are no {level} yet. {level === 'epics' ? 'Tell the product manager in the chat what you want, and it becomes one.' : 'They come once an epic is written and planned.'}</p>}
      <div className="board" ref={board}>
        {columns.map(({ state, cards, more }) => (
          <Column key={state} name={nameOfState(state)} sign={<StateSymbol state={state} />} count={cards.length + more}>
            {cards.map(card => <Card key={card.id} card={card} page={page} opened={card.id === opened} />)}
            {more > 0 && (state === 'done' || state === 'cancelled') &&
              <button type="button" className="more" onClick={() => onMore(state, cards.length + Math.min(more, MORE))}>Show {Math.min(more, MORE)} more</button>}
          </Column>
        ))}
        {empty.length > 0 && <Empty states={empty} />}
      </div>
    </>
  )
}

function Column({ name, sign, count, children }: { name: string, sign: ReactNode, count: number, children: ReactNode }) {
  return (
    <section className="column" aria-label={name}>
      <h2>{sign}{name}<span className="how-many">{count}</span></h2>
      <div className="cards">{children}</div>
    </section>
  )
}

function Empty({ states }: { states: StateName[] }) {
  return (
    <section className="column empty" aria-label="Empty">
      <h2>Empty</h2>
      <ul>{states.map(state => <li key={state}><StateSymbol state={state} />{nameOfState(state)}<span className="how-many">0</span></li>)}</ul>
    </section>
  )
}
