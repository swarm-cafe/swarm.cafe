import type { Meta, StoryObj } from '@storybook/react-vite'
import { Select } from './Select'

const meta: Meta<typeof Select> = { title: 'Select', component: Select, args: { label: 'Branch', options: ['main', 'develop'], value: 'main', onChange: () => {} } }
export default meta
type Story = StoryObj<typeof Select>

export const Chosen: Story = {}
export const NothingChosen: Story = { args: { value: null, hint: 'Select a branch' } }
export const Disabled: Story = { args: { disabled: true } }
export const LongName: Story = { args: { options: ['feature/a-branch-with-a-very-long-name-that-nobody-can-remember'], value: 'feature/a-branch-with-a-very-long-name-that-nobody-can-remember' }, decorators: [Story => <div style={{ display: 'flex', width: 220 }}><Story /></div>] }
