import { useContext, useState } from 'react'
import type { DifficultiesSet, EmployeeSet, TeamShown } from '../data'
import { Avatar, Team as Names } from '../parts/Avatar'
import { Button } from '../parts/Button'
import { Select } from '../parts/Select'
import { Choice, More, Row, Section, Text } from './Field'
import { ModelChoice } from './Models'
import { called, modelsOf } from './models'
import { nameOf, ThePage } from './saves'

export function Team({ shown, project }: { shown: TeamShown, project: string }) {
  const { set, renumbers } = useContext(ThePage)
  const { employees, offered, providers, default_provider: usual, transitions } = shown
  const [adding, setAdding] = useState(false)
  const names = [...new Set([...offered.map(({ name }) => name), ...providers.map(({ provider }) => provider)])]
  const models = offered.filter(({ name }) => name === usual).flatMap(modelsOf)
  const others = offered.filter(({ name }) => !providers.some(({ provider }) => provider === name))
  const levels = providers.find(({ provider }) => provider === usual)?.difficulties.map(({ name }) => name) ?? ['medium']
  return (
    <Names value={employees.map(({ name }) => name)}>
      <p className="about">Who works on {project}, and with which model.</p>
      <Section title={employees.length === 1 ? '1 employee' : `${employees.length} employees`} at="employees" action={<Button disabled={adding || renumbers} onClick={() => setAdding(true)}>Add employee</Button>}>
        <fieldset disabled={renumbers}>
          {employees.map((one, at) => <Employee key={at} at={at} its={one} shown={shown} />)}
          {adding && <NewEmployee shown={shown} onDone={() => setAdding(false)} />}
        </fieldset>
      </Section>
      <More>
        <Section title="Models">
          <Row at="default_provider" title="Provider" about="Whose models the difficulties below are, unless an employee has its own">
            <Choice label="Provider" options={names.map(name => ({ value: name, label: called(name) }))} value={usual} hint="Select a provider" onSave={its => set(['default_provider'], its)} />
          </Row>
          <Row at="transitions" title="Yes or no" about="Decides small questions, such as whether an answer is an approval">
            <Choice label="Yes or no" options={options(models, transitions)} value={transitions} hint="Select a model" onSave={its => set(['transitions'], its)} />
          </Row>
        </Section>
        {providers.map(one => <Difficulties key={one.provider} its={one} shown={shown} />)}
        {others.map(one => (
          <Section key={one.name}>
            <Row at={nameOf(['providers', one.name])} title={called(one.name)} about="It has no difficulties yet">
              <Button onClick={() => void set(['providers', one.name], { difficulties: Object.fromEntries(levels.map(level => [level, modelsOf(one)[0] ?? ''])) })}>Set them</Button>
            </Row>
          </Section>
        ))}
      </More>
    </Names>
  )
}

const options = (models: string[], current: string | null) => (current === null || models.includes(current) ? models : [current, ...models]).map(model => ({ value: model, label: called(model) }))
const levelsOf = ({ providers, default_provider: usual }: TeamShown) => providers.find(({ provider }) => provider === usual)?.difficulties ?? []
const rolesOf = ({ roles }: TeamShown) => roles.map(({ role, called: label }) => ({ value: role, label }))

function Employee({ at, its, shown }: { at: number, its: EmployeeSet, shown: TeamShown }) {
  const { set } = useContext(ThePage)
  const [open, setOpen] = useState(false)
  const role = shown.roles.find(({ role }) => role === its.role)
  const place = nameOf(['employees', at])
  const { name, difficulty, provider, model } = its
  return (
    <Row at={place} except={open ? ['name', 'role', 'personality'] : []} title={name} picture={<Avatar name={name} />}
      about={role && [role.called.toLowerCase() === name.toLowerCase() ? null : role.called, role.does].filter(Boolean).join(' · ')}
      below={open && (
        <div className="inside">
          <Row at={`${place}.name`} title="Name"><Text label="Name" value={name} onSave={its => set(['employees', at, 'name'], its)} /></Row>
          <Row at={`${place}.role`} title="Role"><Choice label="Role" options={rolesOf(shown)} value={role ? role.role : null} hint={its.role || 'Select a role'} onSave={its => set(['employees', at, 'role'], its)} /></Row>
          <Row at={`${place}.personality`} title="Personality" about="How it writes, in your words"><Text label="Personality" kind="lines" value={its.personality} onSave={its => set(['employees', at, 'personality'], its)} /></Row>
          <Row title={`Remove ${name}`} about="Its messages stay">
            <Button onClick={() => { void set(['employees', at], null).then(ended => { if (ended === 'saved') setOpen(false) }) }}>Remove</Button>
          </Row>
        </div>
      )}>
      <ModelChoice label={`Model of ${name}`} value={{ difficulty, provider, model }} offered={shown.offered} difficulties={levelsOf(shown)} onSave={how => set(['employees', at], { ...how })} />
      <button type="button" className="button plain" aria-expanded={open} aria-label={`Edit ${name}`} onClick={() => setOpen(!open)}>{open ? 'Close' : 'Edit'}</button>
    </Row>
  )
}

/** It begins with the model that the others in its role have. */
function NewEmployee({ shown, onDone }: { shown: TeamShown, onDone: () => void }) {
  const { set, forget } = useContext(ThePage)
  const [name, setName] = useState('')
  const [role, setRole] = useState('coder')
  const at = shown.employees.length
  const same = shown.employees.find(one => one.role === role)
  const how = same ? { difficulty: same.difficulty, provider: same.provider, model: same.model } : { difficulty: levelsOf(shown)[0]?.name ?? null, provider: null, model: null }
  const add = () => { void set(['employees', at], { name: name.trim(), role, ...how }, 'adds').then(ended => { if (ended === 'saved') onDone() }) }
  return (
    <Row at={nameOf(['employees', at])} title="New employee" about="It works with the same model as the others in its role">
      <input aria-label="Name of the new employee" placeholder="Name" autoFocus value={name} spellCheck={false} autoComplete="off" onChange={event => setName(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing && name.trim()) add() }} />
      <Select label="Role of the new employee" options={rolesOf(shown)} value={role} onChange={setRole} />
      <Button onClick={() => { forget(); onDone() }}>Cancel</Button>
      <Button kind="main" disabled={!name.trim()} onClick={add}>Add</Button>
    </Row>
  )
}

function Difficulties({ its: { provider, difficulties }, shown }: { its: DifficultiesSet, shown: TeamShown }) {
  const { set } = useContext(ThePage)
  const [name, setName] = useState('')
  const models = shown.offered.filter(({ name }) => name === provider).flatMap(modelsOf)
  const way = ['providers', provider, 'difficulties']
  const add = () => { void set([...way, name.trim()], models[0] ?? '').then(ended => { if (ended === 'saved') setName('') }) }
  return (
    <Section title={`Difficulties of ${called(provider)}`} at={nameOf(way)}>
      {difficulties.map(one => (
        <Row key={one.name} at={nameOf([...way, one.name])} title={called(one.name)}>
          <Choice label={`${called(one.name)} of ${called(provider)}`} options={options(models, one.model || null)} value={one.model || null} hint="Select a model" onSave={its => set([...way, one.name], its)} />
          <button type="button" className="leave" aria-label={`Remove ${one.name}`} onClick={() => void set([...way, one.name], null)}>✕</button>
        </Row>
      ))}
      <Row at={nameOf(name.trim() ? [...way, name.trim()] : ['providers', provider])} title="Another one">
        <input aria-label={`Another difficulty of ${called(provider)}`} placeholder="Name" value={name} spellCheck={false} autoComplete="off" onChange={event => setName(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing && name.trim()) add() }} />
        <Button disabled={!name.trim()} onClick={add}>Add</Button>
      </Row>
    </Section>
  )
}
