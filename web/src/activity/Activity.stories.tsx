import type { Meta, StoryObj } from '@storybook/react-vite'
import { shell } from '../chat/made-up'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { Activity, NothingOpened } from './Activity'
import { activity } from './made-up'

const nothing = { ...shell, new: 0, projects: shell.projects.map(one => ({ ...one, new: 0 })) }

const meta: Meta<typeof Activity> = {
  title: 'Activity',
  component: Activity,
  parameters: { page: true },
  args: { page: activity, several: true, onMore: () => {} },
  decorators: [(Story, { args }) => <Frame sidebar={<Sidebar shell={args.page.items.length > 0 ? shell : nothing} current="/activity" />} side={<NothingOpened />}><Story /></Frame>],
}
export default meta
type Story = StoryObj<typeof Activity>

export const All: Story = { args: { page: { ...activity, more: true } } }
export const WaitsForYou: Story = { play: async ({ canvas, userEvent }) => { await userEvent.click(await canvas.findByRole('button', { name: /^Waits for you/ })) } }
export const Empty: Story = { args: { page: { ...activity, items: [] } } }
