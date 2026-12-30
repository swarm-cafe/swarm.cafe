import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Limits } from './Limits'
import { limits, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Limits> = {
  title: 'Settings of limits', component: Limits, args: { shown: limits },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Limits>

export const Usual: Story = {}
export const WithMore: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByText('More')) } }
