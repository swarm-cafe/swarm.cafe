import type { Meta, StoryObj } from '@storybook/react-vite'
import { Importing } from './Importing'
import { asks, failed, importing, ready, waits } from './made-up'

const meta: Meta<typeof Importing> = {
  title: 'Importing', component: Importing, args: { page: importing, names: { assistant: null } },
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Importing>

export const GoesOn: Story = {}
export const HasNotBegun: Story = { args: { page: waits } }
export const AsksYou: Story = { args: { page: asks } }
export const Ready: Story = { args: { page: ready } }
export const Failed: Story = { args: { page: failed } }
