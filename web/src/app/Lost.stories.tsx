import type { Meta, StoryObj } from '@storybook/react-vite'
import { Lost } from './Lost'

const meta: Meta<typeof Lost> = { title: 'Connection lost', component: Lost }
export default meta

export const Shown: StoryObj<typeof Lost> = {}
