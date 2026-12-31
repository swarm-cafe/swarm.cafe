import type { Meta, StoryObj } from '@storybook/react-vite'
import { shell } from '../chat/made-up'
import { Sidebar } from './Sidebar'

const quiet = { ...shell, new: 0, projects: shell.projects.map(one => ({ ...one, new: 0 })), channels: shell.channels.map(one => ({ ...one, unread: 0 })) }
const long = 'the one that looks after every translation'

const meta: Meta<typeof Sidebar> = {
  title: 'Sidebar',
  component: Sidebar,
  args: { shell, current: '/activity' },
  decorators: [Story => <div style={{ height: 560 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Sidebar>

export const NothingNew: Story = { args: { shell: quiet } }
export const SomethingNew: Story = { args: { shell: { ...shell, help_unread: 1 } } }
export const ChannelOpen: Story = { args: { current: '/p/shop/channels/general' } }
export const EmployeeOpen: Story = { args: { current: '/p/shop/employees/coder' } }
export const WithoutAProject: Story = { args: { shell: { ...quiet, project: null, projects: [], channels: [], employees: [], help_unread: 1 }, current: '/help' } }
export const LongNames: Story = {
  args: {
    shell: { ...shell, project: long, projects: [{ name: long, employees: 5, new: 0, note: null }, shell.projects[1]!], channels: [{ name: long.replaceAll(' ', '-'), unread: 128 }], employees: [{ name: long, tag: '', working: true }] },
  },
}
