import type { Meta, StoryObj } from '@storybook/react-vite'
import type { Editor, JSONContent } from '@tiptap/core'
import { Refused } from '../app/api'
import { keep, keyOf } from './drafts'
import { message, shell } from './made-up'
import { MessageBox } from './MessageBox'

const place = { channel: 'product', thread: null, ticket: null }
const known = { employees: shell.employees, channels: shell.channels.map(({ name }) => name) }
const tickets = [
  { id: 1, level: 'epic', title: 'Gift cards' },
  { id: 12, level: 'epic', title: 'Cards that are sent by email, in fixed amounts and in all three languages of the shop' },
  { id: 18, level: 'task', title: 'The page with the amounts' },
]

const meta: Meta<typeof MessageBox> = {
  title: 'Message box',
  component: MessageBox,
  args: { project: 'shop', place, hint: 'Message #product', known, onSend: async () => {} },
  decorators: [Story => <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', width: 700, height: 300 }}><Story /></div>],
  beforeEach: () => {
    const { fetch } = window
    window.fetch = async () => new Response(JSON.stringify({ tickets }))
    sessionStorage.clear()
    return () => {
      window.fetch = fetch
      sessionStorage.clear()
    }
  },
}
export default meta
type Story = StoryObj<typeof MessageBox>

const text = (text: string, ...marks: string[]): JSONContent => ({ type: 'text', text, marks: marks.map(type => ({ type })) })
const paragraph = (...content: JSONContent[]): JSONContent => ({ type: 'paragraph', content })
const begun = (...content: JSONContent[]) => () => keep(keyOf('shop', place), { doc: { type: 'doc', content } })
const types = (what: string): Story['play'] => async ({ canvas }) => {
  const box = await canvas.findByRole('textbox')
  ;(box as unknown as { editor: Editor }).editor.commands.insertContent(what)
}

export const Empty: Story = {}
export const Formatted: Story = {
  beforeEach: begun(
    paragraph(text('Please look at this '), text('today', 'bold'), text(', '), { type: 'mention', attrs: { id: 'qa-lead' } }, text(':')),
    { type: 'bulletList', content: [
      { type: 'listItem', content: [paragraph(text('the build is '), text('red', 'italic'))] },
      { type: 'listItem', content: [paragraph(text('npm test', 'code'), text(' fails'))] },
    ] },
    { type: 'codeBlock', attrs: { language: 'ts' }, content: [{ type: 'text', text: 'expect(card.valid).toBe(true)' }] },
    { type: 'blockquote', content: [paragraph(text('It worked yesterday.'))] },
  ),
}
export const EmployeesSuggested: Story = {
  play: async context => {
    await types('Can you look at this, @')!(context)
    await context.canvas.findByRole('listbox')
  },
}
export const TicketsSuggested: Story = {
  play: async context => {
    await types('It belongs to #1')!(context)
    await context.canvas.findByText('Gift cards')
  },
}
export const NotSent: Story = {
  args: { onSend: async () => { throw new Refused('nobody has the tag @codr, only @human, @product-manager, @dev-lead, @coder, @qa-lead, @ci-agent. When it isn\'t meant as one, write it as code: `@codr`', null, 409) } },
  beforeEach: begun(paragraph(text('@codr go on with this'))),
  play: async ({ canvas, userEvent }) => {
    await canvas.findByText('@codr go on with this')
    await userEvent.click(canvas.getByRole('button', { name: 'Send' }))
    await canvas.findByRole('alert')
  },
}
export const Instructions: Story = { args: { hint: 'Message #instructions', note: 'What you write here holds for every employee.' } }
export const Correction: Story = { args: { hint: 'Reply', corrects: message(3, 'human', '05T09:05', 'Three **years**.') } }
export const AddressOfALink: Story = {
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole('button', { name: 'Link' }))
    await userEvent.type(canvas.getByRole('textbox', { name: 'Address of the link' }), 'https://example.org')
  },
}
