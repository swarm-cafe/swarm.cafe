import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Repositories } from './Repositories'
import { repositories, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Repositories> = {
  title: 'Settings of repositories', component: Repositories, args: { shown: repositories, project: 'shop' },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Repositories>

export const Several: Story = {}
export const Opened: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Edit shop' })) } }
export const OthersAreAdded: Story = { args: { shown: { ...repositories, repositories: repositories.repositories.slice(0, 1), adds: true } } }
export const Adds: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Add repository' })) } }
