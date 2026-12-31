import { useContext } from 'react'
import type { ModelsShown, ProviderOffered } from '../data'
import { Choice, Row, Section } from './Field'
import { choices, how, key, type How } from './models'
import { ThePage, type Ended } from './saves'

interface Props {
  label: string
  value: How
  offered: ProviderOffered[]
  /** only an employee's model can be set by one */
  difficulties?: { name: string, model: string }[]
  onSave: (value: How) => Promise<Ended>
}

export function ModelChoice({ label, value, offered, difficulties, onSave }: Props) {
  const isSet = value.difficulty !== null || value.model !== null
  return <Choice label={label} value={isSet ? key(value) : null} hint="Select a model" options={choices(offered, value, difficulties)} onSave={its => onSave(how(its))} />
}

export function Models({ shown: { assistant, importer, offered } }: { shown: ModelsShown }) {
  const { set } = useContext(ThePage)
  const row = (at: 'assistant' | 'importer', title: string, about: string, its: { provider: string | null, model: string | null }) => (
    <Row at={at} title={title} about={about}>
      <ModelChoice label={title} value={{ ...its, difficulty: null }} offered={offered} onSave={({ provider, model }) => set([at], { provider, model })} />
    </Row>
  )
  return <>
    <p className="about">For the work that belongs to no project.</p>
    <Section>
      {row('assistant', 'Assistant', 'Answers in #help', assistant)}
      {row('importer', 'Import', 'Finds out how a new project is checked', importer)}
    </Section>
  </>
}
