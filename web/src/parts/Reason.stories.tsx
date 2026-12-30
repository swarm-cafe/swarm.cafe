import type { Meta, StoryObj } from '@storybook/react-vite'
import { Reason } from './Reason'

const meta: Meta<typeof Reason> = { title: 'Reason', component: Reason }
export default meta
type Story = StoryObj<typeof Reason>

export const WithACommand: Story = { args: { text: 'The token was refused. Sign in again with `swarmcafe login github`' } }
