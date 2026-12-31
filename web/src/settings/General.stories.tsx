import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { General } from './General'
import { general, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof General> = {
  title: 'Settings of general', component: General, args: { shown: general, project: 'shop' },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof General>

export const Usual: Story = {}
export const WithEverything: Story = { args: { shown: { ...general, approval: 'merge_request', where: 'project', protected: ['docs/design/**', 'api/*.md'], author_name: 'Olive Owner', author_address: 'olive@example.com' } }, play: async ({ canvas }) => { await userEvent.click(canvas.getByText('More')) } }
