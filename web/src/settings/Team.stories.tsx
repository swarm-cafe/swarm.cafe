import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Team } from './Team'
import { team, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Team> = {
  title: 'Settings of the team', component: Team, args: { shown: team, project: 'shop' },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Team>

export const Usual: Story = {}
export const EmployeeOpened: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Edit QA lead' })) } }
export const Adds: Story = {
  play: async ({ canvas }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Add employee' }))
    await userEvent.type(canvas.getByRole('textbox', { name: 'Name of the new employee' }), 'Ada')
  },
}
export const WithMore: Story = { args: { shown: { ...team, offered: [...team.offered, { name: 'other', models: ['one'], efforts: [] }] } }, play: async ({ canvas }) => { await userEvent.click(canvas.getByText('More')) } }
