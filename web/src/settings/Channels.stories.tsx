import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Channels } from './Channels'
import { channels, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Channels> = {
  title: 'Settings of channels', component: Channels, args: { shown: channels },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Channels>

export const Usual: Story = {}
export const Opened: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Edit dev' })) } }
export const Adds: Story = {
  play: async ({ canvas }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Add channel' }))
    await userEvent.type(canvas.getByRole('textbox', { name: 'Name of the new channel' }), 'dev')
  },
}
