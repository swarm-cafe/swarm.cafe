import type { Meta, StoryObj } from '@storybook/react-vite'
import { Card } from './Card'
import { board, card } from './made-up'

const meta: Meta<typeof Card> = {
  title: 'Card',
  component: Card,
  args: { page: board, card: card(27, 'Search that forgives typos', 'ready', { waits_for: 'Waits for a free coder' }) },
  decorators: [Story => <div style={{ width: 244, padding: 8 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Card>

export const Waits: Story = {}
export const WaitsForYou: Story = { args: { card: card(31, 'Reviews with photos', 'backlog', { waits_for: 'Waits for your yes', waits_for_you: true, comments: 3 }) } }
export const SeveralWork: Story = { args: { card: card(18, 'Gift cards by email', 'in_progress', { who: ['coder', 'QA lead', 'dev lead', 'CI agent'], done: 1, children: 3, comments: 12 }) } }
export const TheSwarmWorks: Story = { args: { card: card(18, 'Gift cards by email', 'release', { waits_for: 'The swarm works on it', done: 3, children: 3 }) } }
export const Halted: Story = { args: { card: card(18, 'Gift cards by email', 'in_progress', { who: ['coder'], waits_for: 'coder is halted on #42', done: 1, children: 3 }) } }
export const OnlyATitle: Story = { args: { card: card(12, 'Pay by card', 'done') } }
export const Opened: Story = { args: { opened: true } }
export const LongTexts: Story = {
  args: { card: card(1204, 'Everybody who has bought something can see the invoices of all orders since Rindfleischetikettierungsueberwachung', 'blocked', { who: ['coder'], waits_for: 'Waits for: the package is published in the registry of the company, version 3.2 or later', waits_for_you: true, done: 11, children: 24, comments: 128 }) },
}
