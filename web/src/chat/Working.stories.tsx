import type { Meta, StoryObj } from '@storybook/react-vite'
import { Working } from './Working'

const meta: Meta<typeof Working> = { title: 'Working on an answer', component: Working, args: { on: [{ employee: 'coder', run: '/p/shop/runs/3' }] } }
export default meta
type Story = StoryObj<typeof Working>

export const OneOfThem: Story = {}
export const SeveralOfThem: Story = { args: { on: ['coder', 'QA lead', 'dev lead'].map((employee, at) => ({ employee, run: `/p/shop/runs/${at}` })) } }
