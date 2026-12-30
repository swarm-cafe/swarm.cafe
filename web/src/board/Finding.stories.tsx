import type { Meta, StoryObj } from '@storybook/react-vite'
import { Finding } from './Finding'
import { withFindings } from './made-up'

const [conflict, wanted] = withFindings.findings
const meta: Meta<typeof Finding> = {
  title: 'Finding',
  component: Finding,
  args: { finding: conflict, project: 'shop', names: {} },
  decorators: [Story => <div style={{ width: 452, padding: 12 }} className="ticket-pane"><ul className="lines"><li><Story /></li></ul></div>],
}
export default meta
type Story = StoryObj<typeof Finding>

export const BeingFixed: Story = {}
export const NobodyFixesItYet: Story = { args: { finding: wanted } }
