import type { Meta, StoryObj } from '@storybook/react-vite'
import { Icon, icons } from './Icon'

const meta: Meta<typeof Icon> = {
  title: 'Icon',
  component: Icon,
  args: { name: 'activity' },
  render: () => <div style={{ display: 'flex', gap: 14 }}>{icons.map(name => <Icon key={name} name={name} />)}</div>,
}
export default meta

export const All: StoryObj<typeof Icon> = {}
