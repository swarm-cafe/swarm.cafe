import type { Meta, StoryObj } from '@storybook/react-vite'
import { expect, waitFor } from 'storybook/test'
import { shell } from '../chat/made-up'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { building, finished, run } from './made-up'
import { Run } from './Run'

const meta: Meta<typeof Run> = {
  title: 'Run',
  component: Run,
  parameters: { page: true },
  args: { page: building, names: {}, onMore: () => {} },
  decorators: [Story => <Frame sidebar={<Sidebar shell={shell} current={null} />}><Story /></Frame>],
}
export default meta
type Story = StoryObj<typeof Run>

export const GoesOn: Story = {}
export const ToolsOpened: Story = {
  play: async ({ canvas, canvasElement }) => {
    const rows = canvasElement.querySelectorAll('details')
    for (const at of [1, 3]) rows[at]!.open = true
    await waitFor(() => { for (const at of [1, 3]) expect(rows[at]!.querySelector('pre')).not.toBeNull() })
    const list = canvas.getByTestId('said')
    list.scrollTop = list.scrollHeight // whether it's there by itself depends on what came first, the rows or its first look at its size
  },
}
export const Failed: Story = { args: { page: finished } }
export const OfAnImport: Story = { args: { page: { ...building, who: 'An agent', employee: false, model: null, effort: null, its: run('import-1', 'imports shop', null), said: building.said.slice(0, 2) } } }
export const RecordIsGone: Story = { args: { page: { ...finished, said: [], more: false, note: 'The record of this run is gone. It was in /home/me/.swarmcafe/default/shop/runs/41.ndjson' } } }
