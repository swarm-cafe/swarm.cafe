import type { Meta, StoryObj } from '@storybook/react-vite'
import { Drawing } from './Drawing'
import { ofEpics, workflow } from './made-up'

/** All of it, also what a window has no room for. */
const meta: Meta<typeof Drawing> = { title: 'Drawing of the workflow', component: Drawing, args: { page: ofEpics, selected: null, onSelect: () => {} } }
export default meta
type Story = StoryObj<typeof Drawing>

export const Epic: Story = {}
export const EpicReleaseSelected: Story = { args: { selected: { state: 'release', target: null } } }
export const EpicBlockedSelected: Story = { args: { selected: { state: 'blocked', target: null } } }
export const StoryInProgressSelected: Story = { args: { page: workflow('story'), selected: { state: 'in_progress', target: null } } }
export const TaskReviewSelected: Story = { args: { page: workflow('task'), selected: { state: 'qa_review', target: null } } }
export const TaskReadySelected: Story = { args: { page: workflow('task'), selected: { state: 'ready', target: 'done' } } }
