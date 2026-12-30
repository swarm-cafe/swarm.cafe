import type { Meta, StoryObj } from '@storybook/react-vite'
import { SidePane } from './SidePane'

const meta: Meta<typeof SidePane> = {
  title: 'Side pane',
  component: SidePane,
  args: { title: 'Thread', onClose: () => {} },
  decorators: [Story => <div style={{ display: 'grid', height: 300 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof SidePane>

export const Short: Story = { args: { children: 'The button in the header is green again.' } }
export const Scrolling: Story = {
  args: { children: Array.from({ length: 20 }, (_, i) => <p key={i}>Line {i + 1} of a long thread</p>) },
}
export const Wide: Story = { args: { title: 'Epic', of: '#18', wide: true, children: 'Customers buy a gift card in the shop.' } }
