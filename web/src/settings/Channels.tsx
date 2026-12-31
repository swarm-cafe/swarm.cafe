import { useContext, useState } from 'react'
import type { ChannelSet, ChannelsShown } from '../data'
import { Button } from '../parts/Button'
import { Row, Section, Several } from './Field'
import { nameOf, ThePage } from './saves'

export function Channels({ shown: { channels, employees } }: { shown: ChannelsShown }) {
  const [adding, setAdding] = useState(false)
  const number = channels.length + 1
  return <>
    <p className="about">You are in all of them.</p>
    <Section title={number === 1 ? '1 channel' : `${number} channels`} at="channels" action={<Button disabled={adding} onClick={() => setAdding(true)}>Add channel</Button>}>
      <Row title="# general" about="Everyone" />
      {channels.map(one => <Channel key={one.name} its={one} employees={employees} />)}
      {adding && <NewChannel there={channels.map(({ name }) => name)} onDone={() => setAdding(false)} />}
    </Section>
  </>
}

function Channel({ its: { name, members }, employees }: { its: ChannelSet, employees: string[] }) {
  const { set } = useContext(ThePage)
  const [open, setOpen] = useState(false)
  return (
    <Row at={nameOf(['channels', name])} title={`# ${name}`} about={members.length > 0 ? members.join(', ') : 'Nobody yet'} below={open && (
      <div className="inside">
        <Row title="Who is in it" below={<div className="line"><Several label={`Who is in ${name}`} options={employees} value={members} onSave={its => set(['channels', name], its)} /></div>} />
        <Row title={`Remove # ${name}`}><Button onClick={() => void set(['channels', name], null)}>Remove</Button></Row>
      </div>
    )}>
      <button type="button" className="button plain" aria-expanded={open} aria-label={`Edit ${name}`} onClick={() => setOpen(!open)}>{open ? 'Close' : 'Edit'}</button>
    </Row>
  )
}

function NewChannel({ there, onDone }: { there: string[], onDone: () => void }) {
  const { set, forget } = useContext(ThePage)
  const [typed, setTyped] = useState('')
  const name = typed.trim().replace(/^#\s*/, '')
  const isThere = there.includes(name) // it would lose everyone in it
  const add = () => { void set(['channels', name], []).then(ended => { if (ended === 'saved') onDone() }) }
  return (
    <Row at={name && !isThere ? nameOf(['channels', name]) : 'channels'} title="New channel" why={isThere ? `There is a channel ${name} already` : null}>
      <input aria-label="Name of the new channel" placeholder="design" autoFocus value={typed} spellCheck={false} autoComplete="off" autoCapitalize="off" onChange={event => setTyped(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing && name && !isThere) add() }} />
      <Button onClick={() => { forget(); onDone() }}>Cancel</Button>
      <Button kind="main" disabled={!name || isThere} onClick={add}>Add</Button>
    </Row>
  )
}
