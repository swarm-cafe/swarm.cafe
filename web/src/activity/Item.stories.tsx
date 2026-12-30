import type { Meta, StoryObj } from '@storybook/react-vite'
import { Item } from './Item'
import { item, items } from './made-up'

const long = item('shop/70', '05T09:40', 'Thread in #a-channel-with-a-very-long-name-that-nobody-wants-to-type', 'an employee with a really long name for a small list',
  'A text that goes on and on, since somebody had a lot to say about the invoices, the tax, the totals, the small print below them and everything else.', { new: true })
const meta: Meta<typeof Item> = {
  title: 'Item of Activity',
  component: Item,
  args: { opened: false, several: true, item: items[0] },
  decorators: [Story => <div style={{ width: 400 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Item>

export const NewAndWaits: Story = {}
export const Opened: Story = { args: { item: { ...items[0]!, new: false }, opened: true } }
export const Tag: Story = { args: { item: items[2] } }
export const Merged: Story = { args: { item: items[7] } }
export const OnlyOneProject: Story = { args: { item: items[4], several: false } }
export const LongTexts: Story = { args: { item: long } }
