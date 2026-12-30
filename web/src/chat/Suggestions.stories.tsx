import type { Meta, StoryObj } from '@storybook/react-vite'
import { shell } from './made-up'
import { Suggestions } from './Suggestions'

const meta: Meta<typeof Suggestions> = {
  title: 'Suggestions',
  component: Suggestions,
  args: { id: 'list', selected: 0, onTake: () => {} },
  decorators: [Story => <div style={{ width: 460 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Suggestions>

export const Employees: Story = { args: { all: shell.employees.map(({ name, tag }) => ({ kind: 'employee', name, text: tag })), selected: 1 } }
export const ChannelsAndTickets: Story = {
  args: {
    all: [
      { kind: 'channel', text: 'dev' },
      { kind: 'ticket', text: '12', title: 'Cards that are sent by email, in fixed amounts and in all three languages of the shop' },
      { kind: 'ticket', text: '18', title: 'The page with the amounts' },
    ],
  },
}
