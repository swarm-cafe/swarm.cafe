import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { shell } from '../chat/made-up'
import { general, settings } from './made-up'
import { Settings, SettingsNav } from './Settings'

const meta: Meta<typeof Settings> = {
  title: 'Settings', component: Settings, args: { page: settings(general) },
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Settings>

export const FileCannotBeRead: Story = {
  args: { page: settings(general, { wrong: [{ at: '', why: "the file isn't valid YAML in line 12: expected the node content, but found '<stream end>'" }] }, { shown: null }) },
}
export const MistakesInTheFile: Story = {
  args: { page: settings({ ...general, approval: null }, { wrong: [{ at: 'approval', why: "there is no 'boss', only none, owner, merge_request" }, { at: 'employees[2].difficulty', why: "there is no 'hard', only high, medium, low" }] }) },
}
export const AppliesLater: Story = { args: { page: settings({ ...general, approval: 'owner' }, { later: ['approval', 'protected[0]'] }) } }
export const OfAnArchivedProject: Story = {
  args: { page: settings(general, {}, { fixed: "The settings of shop can't be changed, since it's archived. Unarchive it first" }) },
}
export const Refused: Story = {
  beforeEach: () => {
    const before = window.fetch
    window.fetch = async () => new Response(JSON.stringify({ error: "'merge_request' is for a project on GitHub, and nobody can approve anything elsewhere. Set it to owner, and you approve every merge", field: 'approval' }), { status: 400 })
    return () => { window.fetch = before }
  },
  play: async ({ canvas }) => {
    await userEvent.click(canvas.getByRole('switch', { name: 'Approval on GitHub' }))
    await canvas.findByRole('alert')
  },
}
const nav = (args: Parameters<typeof SettingsNav>[0]): Story => ({ render: () => <div style={{ height: 560 }}><SettingsNav {...args} /></div> })
export const Navigation: Story = nav({ shell, current: '/settings/p/shop/general' })
export const NavigationWithoutAProject: Story = nav({ shell: { ...shell, project: null, projects: [] }, current: '/settings/limits' })
