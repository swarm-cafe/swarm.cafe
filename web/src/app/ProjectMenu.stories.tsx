import type { Meta, StoryObj } from '@storybook/react-vite'
import { ProjectMenu } from './ProjectMenu'

const projects = [
  { name: 'shop', employees: 5, new: 1, note: null },
  { name: 'blog', employees: 1, new: 2, note: null },
  { name: 'a shop for everything that nobody needs', employees: 5, new: 0, note: 'needs your answer' },
]
const meta: Meta<typeof ProjectMenu> = {
  title: 'Project menu',
  component: ProjectMenu,
  args: { swarm: 'default', project: 'shop', projects },
  decorators: [Story => <div style={{ width: 320, height: 420 }}><div style={{ width: 260, background: 'var(--sb-bg)' }}><Story /></div></div>],
}
export default meta
type Story = StoryObj<typeof ProjectMenu>

const open: Story['play'] = async ({ canvas, userEvent }) => { await userEvent.click(await canvas.findByRole('button')) }

export const Closed: Story = {}
export const Open: Story = { play: open }
export const WithoutAProject: Story = { args: { project: null, projects: [] }, play: open }
