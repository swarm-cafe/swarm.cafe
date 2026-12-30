import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Checks } from './Checks'
import { checks, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Checks> = {
  title: 'Settings of checks', component: Checks, args: { shown: checks, project: 'shop' },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Checks>

export const Imported: Story = {}
export const Adopted: Story = { args: { shown: { ...checks, scripts: [], adopted: ['shop'] } } }
export const ScriptOpened: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Edit check' })) } }
export const ToolsOpened: Story = {
  play: async ({ canvas }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Edit the tools' }))
    await userEvent.click(canvas.getByText('More'))
  },
}
