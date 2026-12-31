import { useContext } from 'react'
import type { LimitsShown } from '../data'
import { Count, More, Row, Section } from './Field'
import { nameOf, ThePage, type Way } from './saves'

interface Props { path: Way, title: string, about?: string, value: number | null, unit?: string }

function Limit({ path, title, value, about, unit }: Props) {
  const { set } = useContext(ThePage)
  return <Row at={nameOf(path)} title={title} about={about}><Count label={title} value={value} unit={unit} onSave={its => set(path, its)} /></Row>
}

export function Limits({ shown }: { shown: LimitsShown }) {
  return <>
    <p className="about">They hold for all projects together.</p>
    <Section title="At once">
      <Limit path={['limits', 'coders']} title="Coders" about="How many tasks are built at the same time" value={shown.coders} />
      <Limit path={['slots', 'check']} title="Checks" about="On this machine, over all swarms" value={shown.check} />
      <Limit path={['slots', 'verify']} title="Whole suites" about="On this machine, over all swarms" value={shown.verify} />
    </Section>
    <Section title="Website">
      <Limit path={['port']} title="Port" about="Only this machine can open it" value={shown.port} />
    </Section>
    <More>
      <Section title="How long somebody may work">
        <Limit path={['limits', 'coder_minutes']} title="On a task" value={shown.coder_minutes} unit="minutes" />
        <Limit path={['limits', 'answer_minutes']} title="On an answer or a review" value={shown.answer_minutes} unit="minutes" />
        <Limit path={['limits', 'plan_minutes']} title="On a plan" about="Also on starting an epic" value={shown.plan_minutes} unit="minutes" />
        <Limit path={['limits', 'ci_minutes']} title="On an epic, as the CI agent" value={shown.ci_minutes} unit="minutes" />
      </Section>
      <Section title="Talking">
        <Limit path={['limits', 'thread_messages']} title="Messages in a thread" about="Between employees, without a word from you" value={shown.thread_messages} />
      </Section>
    </More>
  </>
}
