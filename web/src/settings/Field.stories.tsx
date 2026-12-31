import type { Meta, StoryObj } from '@storybook/react-vite'
import { Choice, Count, Lines, More, Row, Section, Several, Text, Toggle } from './Field'
import type { Ended } from './saves'
import './Settings.css'

const saves = async (): Promise<Ended> => 'saved'
const meta: Meta<typeof Row> = {
  title: 'Setting', component: Row, args: { title: 'Port', about: 'Only this machine can open it' },
  decorators: [Story => <div className="settings" style={{ width: 700 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Row>

export const EachKind: Story = {
  render: () => <>
    <Section title="A section">
      <Row title="Text"><Text label="Text" value="swarm/" onSave={saves} /></Row>
      <Row title="Nothing yet"><Text label="Nothing yet" value={null} placeholder="github.com/you/settings" onSave={saves} /></Row>
      <Row title="A number" about="With what it counts"><Count label="A number" value={60} unit="minutes" onSave={saves} /></Row>
      <Row title="Lines"><Lines label="Lines" value={['docs/design/**', 'api/*.md']} onSave={saves} /></Row>
      <Row title="One of them"><Choice label="One of them" options={['main', 'develop']} value="main" onSave={saves} /></Row>
      <Row title="Any of them"><Several label="Any of them" options={['dev lead', 'coder', 'QA lead']} value={['coder']} onSave={saves} /></Row>
      <Row title="On"><Toggle label="On" value onSave={saves} /></Row>
      <Row title="Off"><Toggle label="Off" value={false} onSave={saves} /></Row>
    </Section>
    <More><p>Rarely needed</p></More>
  </>,
}
export const Wrong: Story = { args: { why: "it's 80, but it has to be at least 1024", children: <Count label="Port" value={80} onSave={saves} /> } }
export const Later: Story = { args: { later: true, children: <Count label="Port" value={4848} onSave={saves} /> } }
