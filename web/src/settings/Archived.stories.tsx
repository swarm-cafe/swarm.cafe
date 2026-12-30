import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Archived } from './Archived'
import { archived, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Archived> = {
  title: 'Settings of archived projects', component: Archived, args: { shown: archived },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Archived>

export const Several: Story = {}
export const None: Story = { args: { shown: { ...archived, projects: [] } } }
export const CouldNotComeBack: Story = { args: { shown: { ...archived, projects: [{ ...archived.projects[0]!, why: "git@example.com:you/old-shop can't be reached" }] } } }
export const Deletes: Story = {
  play: async ({ canvas }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Delete' }))
    await userEvent.type(canvas.getByRole('textbox'), 'old-shop')
  },
}
