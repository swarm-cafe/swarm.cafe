import type { Meta, StoryObj } from '@storybook/react-vite'
import { useEditor } from '@tiptap/react'
import { useState } from 'react'
import { extensions, Holder } from './keys'
import { Toolbar } from './Toolbar'

/** `on`: the formatting of where you write. */
function Shown({ on }: { on: string[] }) {
  const [all] = useState(() => extensions(new Holder()))
  const content = { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'x', marks: on.map(type => ({ type })) }] }] }
  return <div className="message-box"><Toolbar editor={useEditor({ extensions: all, content, injectCSS: false })} /></div>
}

const meta: Meta<typeof Shown> = { title: 'Toolbar', component: Shown, args: { on: [] } }
export default meta

export const Plain: StoryObj<typeof Shown> = {}
export const Pressed: StoryObj<typeof Shown> = { args: { on: ['bold', 'strike'] } }
