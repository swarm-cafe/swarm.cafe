import type { Meta, StoryObj } from '@storybook/react-vite'
import { shell } from '../chat/made-up'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { cameBackTwice, ofEpics, ofGiftCards, waits, workflow } from './made-up'
import { Workflow } from './Workflow'

const meta: Meta<typeof Workflow> = {
  title: 'Workflow',
  component: Workflow,
  parameters: { page: true },
  args: { page: ofEpics, onLevel: () => {} },
  decorators: [Story => <Frame sidebar={<Sidebar shell={shell} current="/p/shop/workflow/epic" />}><Story /></Frame>],
}
export default meta
type Story = StoryObj<typeof Workflow>

export const OfAnEpic: Story = {}
export const OfAStory: Story = { args: { page: workflow('story') } }
export const OfATask: Story = { args: { page: workflow('task') } }
export const WithATicket: Story = { args: { page: ofGiftCards } }
export const CameBackTwice: Story = { args: { page: cameBackTwice } }
export const WaitsForAnAnswer: Story = { args: { page: waits } }
export const ArrowSelected: Story = { play: async ({ canvas, userEvent }) => { await userEvent.click(canvas.getByRole('button', { name: 'From CI to In Progress' })) } }
export const ChoosingATicket: Story = { args: WithATicket.args, play: async ({ canvas, userEvent }) => { await userEvent.click(canvas.getByRole('button', { name: '#18 Gift cards by email' })) } }
