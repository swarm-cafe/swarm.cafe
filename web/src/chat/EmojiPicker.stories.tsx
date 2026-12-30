import type { Meta, StoryObj } from '@storybook/react-vite'
import { EmojiPicker } from './EmojiPicker'

const meta: Meta<typeof EmojiPicker> = { title: 'Emoji', component: EmojiPicker, args: { onPick: () => {}, onClose: () => {} } }
export default meta
type Story = StoryObj<typeof EmojiPicker>

const search = (word: string): Story['play'] => async ({ canvas, userEvent }) => { await userEvent.type(await canvas.findByRole('textbox'), word) }

export const All: Story = {}
export const Found: Story = { play: search('heart') }
export const NotFound: Story = { play: search('nothing like it') }
