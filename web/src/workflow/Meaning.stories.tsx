import type { Meta, StoryObj } from '@storybook/react-vite'
import { ofEpics, ofGiftCards, workflow } from './made-up'
import { Meaning } from './Meaning'

const meta: Meta<typeof Meaning> = { title: 'Meaning', component: Meaning, args: { page: ofEpics, selected: { state: 'in_progress', target: null } } }
export default meta
type Story = StoryObj<typeof Meaning>

export const WithATicket: Story = { args: { page: ofGiftCards } }
export const OfATransition: Story = { args: { selected: { state: 'ci', target: 'in_progress' } } }
export const BackToWhereItWas: Story = { args: { page: workflow('task'), selected: { state: 'blocked', target: 'ci' } } }
export const TheEnd: Story = { args: { selected: { state: 'done', target: null } } }
export const NothingSelected: Story = { args: { selected: null } }
