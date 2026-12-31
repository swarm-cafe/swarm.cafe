import type { Meta, StoryObj } from '@storybook/react-vite'
import { Avatar, Team, YOU } from './Avatar'

const names = [YOU, 'product manager', 'dev lead', 'coder', 'QA lead', 'CI agent', 'Ada', 'Jürgen', 'shop', 'blog']
const meta: Meta<typeof Avatar> = {
  title: 'Avatar',
  component: Avatar,
  args: { name: YOU },
  render: () => <>{(['huge', 'large', 'medium', 'small'] as const).map(size => (
    <div key={size} style={{ display: 'flex', gap: 10, marginBottom: 10 }}>{names.map(name => <Avatar key={name} name={name} size={size} />)}</div>
  ))}</>,
}
export default meta

export const All: StoryObj<typeof Avatar> = {}
/** Nobody has the colour of another one, as long as there are enough. */
export const OfOneProject: StoryObj<typeof Avatar> = {
  render: () => {
    const team = ['product manager', 'dev lead', 'coder', 'QA lead', 'CI agent', 'Ada', 'Jürgen', 'engineering manager']
    return <Team value={team}><div style={{ display: 'flex', gap: 10 }}>{team.map(name => <Avatar key={name} name={name} />)}</div></Team>
  },
}
