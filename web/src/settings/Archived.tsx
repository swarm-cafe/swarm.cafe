import { useContext, useState } from 'react'
import { chat } from '../app/addresses'
import { write } from '../app/api'
import { when, whole } from '../chat/time'
import type { ArchivedProject, ArchivedShown } from '../data'
import { Avatar } from '../parts/Avatar'
import { Button } from '../parts/Button'
import { Row, Section } from './Field'
import { ThePage } from './saves'

export function Archived({ shown: { projects } }: { shown: ArchivedShown }) {
  return <>
    <p className="about">They are hidden everywhere else.</p>
    {projects.length === 0 ? <p className="none">No project is archived.</p>
      : <Section>{projects.map(one => <Project key={one.name} its={one} />)}</Section>}
  </>
}

function Project({ its: { name, since, state, why } }: { its: ArchivedProject }) {
  const { does } = useContext(ThePage)
  const [typed, setTyped] = useState<string | null>(null)
  const about = state === 'comes_back' ? 'Being unarchived…' : state === 'deleting' ? 'Being deleted…' : <span title={whole(since)}>Archived {when(since)}</span>
  const remove = () => does(name, () => write('delete', { project: name, typed }))
  return (
    <Row at={name} title={state === 'deleting' ? name : <a href={chat(name, 'general')}>{name}</a>} about={about} why={why} picture={<Avatar name={name} />} below={typed !== null && state === 'archived' && (
      <form className="confirms" onSubmit={event => { event.preventDefault(); if (typed === name) void remove() }}>
        <label>
          This deletes all data of {name} for good, with the copies of its repositories on this machine. The repositories themselves stay. Type <b>{name}</b> to delete it.
          <input aria-label={`Type ${name}`} autoFocus value={typed} spellCheck={false} autoComplete="off" autoCapitalize="off" onChange={event => setTyped(event.target.value)} />
        </label>
        <Button onClick={() => setTyped(null)}>Cancel</Button>
        <Button disabled={typed !== name} onClick={() => void remove()}>Delete for good</Button>
      </form>
    )}>
      {state === 'archived' && <>
        <Button onClick={() => void does(name, () => write('unarchive', { project: name }))}>Unarchive</Button>
        {typed === null && <Button onClick={() => setTyped('')}>Delete</Button>}
      </>}
    </Row>
  )
}
