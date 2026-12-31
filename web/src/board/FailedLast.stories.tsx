import type { Meta, StoryObj } from '@storybook/react-vite'
import { FailedLast } from './FailedLast'
import { failed } from './made-up'

const meta: Meta<typeof FailedLast> = {
  title: 'What failed last',
  component: FailedLast,
  args: { failed, project: 'shop', ticket: 42 },
  decorators: [Story => <div style={{ width: 452, padding: 12 }} className="ticket-pane"><Story /></div>],
}
export default meta
type Story = StoryObj<typeof FailedLast>

export const Check: Story = {}
export const MergeOfTheSwarm: Story = { args: { failed: { ...failed, kind: 'merge', output: 'A conflict in shop/cards.py', run: null } } }
export const Cut: Story = {
  args: { failed: { ...failed, kind: 'ci', output: `…${Array.from({ length: 40 }, (_, at) => `tests/test_cards.py::test_card_number_${at + 1} PASSED`).join('\n')}\n1 failed, 40 passed`, all_output: 91 } },
}
