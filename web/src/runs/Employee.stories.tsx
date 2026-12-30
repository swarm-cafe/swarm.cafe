import type { Meta, StoryObj } from '@storybook/react-vite'
import { shell } from '../chat/made-up'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { Employee } from './Employee'
import { coder } from './made-up'

const meta: Meta<typeof Employee> = {
  title: 'Employee',
  component: Employee,
  parameters: { page: true },
  args: { page: coder },
  decorators: [Story => <Frame sidebar={<Sidebar shell={shell} current="/p/shop/employees/coder" />}><Story /></Frame>],
}
export default meta
type Story = StoryObj<typeof Employee>

export const Works: Story = {}
export const HasNotDoneAnything: Story = { args: { page: { ...coder, now: [], before: [] } } }
export const HasLeft: Story = { args: { page: { ...coder, name: 'Ada', now: [], channels: [], model: null, effort: null, note: "Ada isn't in the team any more." } } }
