import type { Meta, StoryObj } from '@storybook/react-vite'
import { every } from './made-up'
import { nameOfState, StateSymbol } from './StateSymbol'

const meta: Meta<typeof StateSymbol> = { title: 'State', component: StateSymbol }
export default meta
type Story = StoryObj<typeof StateSymbol>

export const All: Story = {
  render: () => (
    <div style={{ display: 'grid', gap: 10, padding: 12, fontSize: 13 }}>
      {every.columns.map(({ state }) => <div key={state} style={{ display: 'flex', alignItems: 'center', gap: 8 }}><StateSymbol state={state} />{nameOfState(state)}</div>)}
    </div>
  ),
}
