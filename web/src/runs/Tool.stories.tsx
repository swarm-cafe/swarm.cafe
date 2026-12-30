import type { Meta, StoryObj } from '@storybook/react-vite'
import { building, tool } from './made-up'
import { All, Tool } from './Tool'

const opens: Story['play'] = async ({ canvasElement }) => {
  for (const row of canvasElement.querySelectorAll('details')) row.open = true
  await new Promise(done => setTimeout(done, 50))
}
const meta: Meta<typeof Tool> = {
  title: 'Tool of a run',
  component: Tool,
  args: { its: building.said[5]!, run: '/p/shop/runs/43', goesOn: true, onToggle: () => {} },
  decorators: [Story => <div className="said" style={{ width: 700 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Tool>

export const Closed: Story = {}
export const Command: Story = { play: opens }
export const Change: Story = { args: { its: building.said[3]! }, play: opens }
export const StillGoingOn: Story = { args: { its: building.said[7]! }, play: opens }
export const Failed: Story = { args: { its: tool(1, 'Run npm run a-script-with-a-very-long-name -- --and=an-option --and-another=one-that-does-not-fit-into-the-row', 'npm run a-script-with-a-very-long-name -- \\\n  --and=an-option', 'It broke', { failed: true, all_output: 9 }) }, play: opens }
export const LinkToAll: Story = { render: () => <All run="/p/shop/runs/43" line={9} part="text" /> }
