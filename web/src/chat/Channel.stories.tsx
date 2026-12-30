import type { Meta, StoryObj } from '@storybook/react-vite'
import { Channel, Divider } from './Channel'
import { channel, line, many, message, thread, threads } from './made-up'

const meta: Meta<typeof Channel> = {
  title: 'Channel',
  component: Channel,
  args: { page: channel, names: { 'qa-lead': '/p/shop/employees/QA%20lead' }, highlighted: null, onOlder: () => {} },
  decorators: [Story => <div style={{ display: 'flex', flexDirection: 'column', width: 760, height: 620 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Channel>

const scrolled = (to: number): Story['play'] => async ({ canvas }) => { (await canvas.findByTestId('messages')).scrollTop = to }

export const Messages: Story = {}
export const ThreadOpened: Story = { args: { page: { ...channel, thread } } }
export const Empty: Story = { args: { page: { ...channel, threads: [] } } }
export const ManyMessages: Story = { args: { page: { ...channel, threads: many(1, 60) } } }
export const OlderOnes: Story = { args: { page: { ...channel, threads: many(1, 60), more: true } }, play: scrolled(0) }
export const Corrected: Story = {
  args: { page: { ...channel, threads: [line(message(1, 'human', '05T09:00', 'We ship on Friday.', { replaced_by: 2 }), { replies: 1, last: '2026-01-05T09:10:00Z', who: ['human'] }), ...threads.slice(4)] } },
}
export const NotReadYet: Story = {
  args: { page: { ...channel, threads: [...threads.slice(3), line(message(-1, 'human', '05T09:58', 'Is anybody there?', { waits: true }))], note: 'What you write is read once shop runs.' } },
}
export const OnlyToRead: Story = { args: { page: { ...channel, threads: threads.slice(3), can_write: false, note: "#product isn't in the settings any more, so it can only be read." } } }
export const LongName: Story = { args: { page: { ...channel, channel: 'everything-that-has-to-do-with-translations-into-every-language-of-the-world-and-then-some' } } }
export const Lines: Story = { render: () => <><Divider>Today</Divider><Divider isNew>New</Divider></> }
