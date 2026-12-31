import type { Decorator, Meta, StoryObj } from '@storybook/react-vite'
import { shell } from '../chat/made-up'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { Board } from './Board'
import { board, every, many } from './made-up'

const framed: Decorator = Story => <Frame sidebar={<Sidebar shell={shell} current="/p/shop/board/epics" />}><Story /></Frame>
// all columns side by side, so nothing has to be scrolled
const wide: Decorator = Story => <div style={{ width: 2800, height: 300, display: 'flex', flexDirection: 'column' }}><Story /></div>

const meta: Meta<typeof Board> = {
  title: 'Board',
  component: Board,
  args: { page: board, onLevel: () => {}, onMore: () => {} },
}
export default meta
type Story = StoryObj<typeof Board>

export const Epics: Story = { decorators: [framed], parameters: { page: true } }
export const EveryState: Story = { args: { page: every }, decorators: [wide] }
export const TwoHundredCards: Story = { args: { page: many }, decorators: [framed], parameters: { page: true } }
export const NoTickets: Story = { args: { page: { ...board, columns: [], empty: every.columns.map(({ state }) => state) } }, decorators: [framed], parameters: { page: true } }
