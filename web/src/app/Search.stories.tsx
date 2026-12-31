import type { Meta, StoryObj } from '@storybook/react-vite'
import type { Hits } from '../data'
import { Search } from './Search'

const hits: Hits = {
  left_out: ['blog'],
  found: [
    { project: 'shop', kind: 'message', at: '2026-01-05T09:12:00Z', title: 'Thread in #product', who: 'product manager', text: 'Then this is the epic: Gift cards by email. Shall I start it?', opens: '/p/shop/channels/product/1?message=4' },
    { project: 'shop', kind: 'ticket', at: '2026-01-04T16:30:00Z', title: '#18 Gift cards by email', who: null, text: 'Customers buy a gift card in the shop, and it is sent by email to whoever it is for.', opens: '/p/shop/tickets/18' },
    { project: null, kind: 'message', at: '2026-01-04T10:00:00Z', title: '#help', who: 'human', text: 'Can the shop sell gift cards?', opens: '/help/3?message=3' },
    { project: 'shop', kind: 'message', at: '2026-01-04T09:00:00Z', title: 'Comment on #18', who: 'human', text: `…${'a long comment about gift cards that goes on '.repeat(6)}…`, opens: '/p/shop/tickets/18?message=2' },
  ],
}
const answers = (given: Hits) => () => {
  const { fetch } = window
  window.fetch = async () => new Response(JSON.stringify(given))
  return () => { window.fetch = fetch }
}
const meta: Meta<typeof Search> = {
  title: 'Search',
  component: Search,
  args: { project: 'shop', several: true },
  beforeEach: answers(hits),
  decorators: [Story => <div style={{ width: 640, height: 420 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Search>

const typed: NonNullable<Story['play']> = async ({ canvas, userEvent }) => {
  await userEvent.type(await canvas.findByRole('combobox'), 'gift')
}
export const Closed: Story = {}
export const Results: Story = { play: async context => { await typed(context); await context.canvas.findAllByRole('option') } }
export const NothingFound: Story = { beforeEach: answers({ found: [], left_out: [] }), play: async context => { await typed(context); await context.canvas.findByText(/^Nothing has/) } }
