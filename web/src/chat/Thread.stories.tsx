import type { Meta, StoryObj } from '@storybook/react-vite'
import { channel, message, thread } from './made-up'
import { Thread } from './Thread'

const meta: Meta<typeof Thread> = {
  title: 'Thread',
  component: Thread,
  args: { page: channel, thread, names: {}, highlighted: null, onClose: () => {} },
  decorators: [Story => <div style={{ display: 'grid', height: 560 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Thread>

export const Replies: Story = {}
export const NoReply: Story = { args: { thread: { ...thread, replies: [] } } }
export const SomethingNew: Story = { args: { thread: { ...thread, unread_from: 4, unread_to: 4 } } }
export const SomebodyIsWorking: Story = { args: { thread: { ...thread, working: [{ employee: 'product manager', run: '/p/shop/runs/3' }, { employee: 'QA lead', run: '/p/shop/runs/4' }] } } }
export const Corrected: Story = {
  args: { thread: { ...thread, replies: [message(2, 'human', '05T09:00', 'Two years.', { replaced_by: 3 }), message(3, 'human', '05T09:05', 'Three years.', { replaces: 2 })] } },
}
export const NotReadYet: Story = {
  args: { page: { ...channel, note: 'What you write is read once shop runs.' }, thread: { ...thread, replies: [...thread.replies, message(-1, 'human', '05T09:58', 'And for shops?', { waits: true })] } },
}
