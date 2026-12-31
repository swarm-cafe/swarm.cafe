import type { Meta, StoryObj } from '@storybook/react-vite'
import { Backup } from './Backup'
import { backup, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Backup> = {
  title: 'Settings of the backup', component: Backup, args: { shown: backup },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Backup>

export const None: Story = {}
export const Named: Story = { args: { shown: { ...backup, address: 'git@github.com:you/settings.git' } } }
