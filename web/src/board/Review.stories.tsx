import type { Meta, StoryObj } from '@storybook/react-vite'
import { foundByCI, review } from './made-up'
import { Review } from './Review'

const meta: Meta<typeof Review> = {
  title: 'Review of a ticket',
  component: Review,
  args: { review, project: 'shop', names: {} },
  decorators: [Story => <div style={{ width: 452, padding: 12 }} className="ticket-pane"><div className="lines"><Story /></div></div>],
}
export default meta
type Story = StoryObj<typeof Review>

const open: Story['play'] = ({ canvasElement }) => { canvasElement.querySelector('details')!.open = true }
export const Closed: Story = {}
export const Findings: Story = { play: open }
export const FoundByCI: Story = { args: { review: foundByCI }, play: open }
export const Approved: Story = { args: { review: { ...review, approved: true, findings: [], text: 'Easy to read, and **every rule** has a test.' } }, play: open }
export const NothingSaid: Story = { args: { review: { ...review, approved: true, findings: [], run: null } }, play: open }
