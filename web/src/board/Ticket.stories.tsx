import type { Meta, StoryObj } from '@storybook/react-vite'
import { message, shell } from '../chat/made-up'
import { MessageBox } from '../chat/MessageBox'
import { epic, failing, followUp, foundInCI, halted, inCI, task, waits, withFindings } from './made-up'
import { Ticket } from './Ticket'

const box = (
  <MessageBox project="shop" place={{ channel: null, thread: null, ticket: 18 }} hint="Leave a comment…"
    known={{ employees: shell.employees, channels: [] }} onSend={async () => {}} />
)
const meta: Meta<typeof Ticket> = {
  title: 'Ticket',
  component: Ticket,
  args: { project: 'shop', ticket: epic, names: {}, highlighted: null, onClose: () => {}, onReact: () => {}, box },
  decorators: [Story => <div style={{ display: 'grid', height: 1100, gridTemplateColumns: '500px' }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Ticket>

export const Epic: Story = {}
export const TaskWithReviews: Story = { args: { ticket: task }, play: ({ canvasElement }) => { canvasElement.querySelectorAll('details').forEach(one => { one.open = true }) } }
export const FixedByCI: Story = { args: { ticket: inCI } }
export const FailedCheckAndANote: Story = { args: { ticket: failing } }
export const FoundInCI: Story = { args: { ticket: foundInCI }, play: ({ canvasElement }) => { [...canvasElement.querySelectorAll('details')].at(-1)!.open = true } }
export const FollowUp: Story = { args: { ticket: followUp } }
export const FindingsOfNoReview: Story = { args: { ticket: withFindings } }
export const Halted: Story = { args: { ticket: halted } }
export const WaitsForYou: Story = { args: { ticket: waits } }
export const SomebodyAnswers: Story = {
  args: { ticket: { ...epic, comments: [message(62, 'dev lead', '05T09:30', '@human is that the logo from the header?', { tags_you: true })], working: [{ employee: 'product manager', run: '/p/shop/runs/9' }] } },
}
export const OnlyToRead: Story = { args: { ticket: { ...epic, state: 'cancelled', who: [], can_write: false, note: 'Nobody works in shop any more, so you can only read here.' }, box: undefined, onReact: undefined } }
