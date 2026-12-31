import type { Meta, StoryObj } from '@storybook/react-vite'
import { line, message, threads } from './made-up'
import { Message } from './Message'

const mine = message(7, 'human', '05T08:40', 'Yes, all three languages.', { reactions: threads[3]!.first.reactions })
const meta: Meta<typeof Message> = {
  title: 'Message',
  component: Message,
  args: { message: mine, place: { project: 'shop', channel: 'product', thread: 7 }, names: { coder: '/p/shop/employees/coder' }, onReact: () => {}, onCorrect: () => {} },
  decorators: [Story => <div style={{ width: 640, padding: '20px 0' }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Message>

const button = (name: string): Story['play'] => async ({ canvas, userEvent }) => {
  const its = canvas.getByRole('article')
  its.querySelector('button')?.focus() // the pointer isn't really there, so nothing would show the buttons
  if (name) await userEvent.click(await canvas.findByRole('button', { name }))
}

export const Plain: Story = {}
export const WhatYouCanDo: Story = { args: { line: line(mine), message: { ...mine, run: '/p/shop/runs/3' } }, play: async ({ canvas }) => { (await canvas.findByRole('link', { name: 'Show the run', hidden: true })).closest('article')!.querySelector('.actions')!.classList.add('open') } }
export const AnotherReaction: Story = {
  decorators: [Story => <div style={{ width: 640, minHeight: 340 }}><Story /></div>],
  play: async context => { await button('')!(context); await context.userEvent.click(context.canvas.getByRole('button', { name: 'Another reaction', hidden: true })) },
}
export const ForYou: Story = { args: { message: message(6, 'product manager', '05T08:33', 'Does the text on the card need a translation, @human?', { tags_you: true }) } }
export const Replies: Story = { args: { line: line(mine, { replies: 12, unread: 3, last: '2026-01-05T09:40:00Z', who: ['QA lead', 'human', 'coder', 'dev lead', 'CI agent'] }) } }
export const Corrected: Story = { args: { message: { ...mine, replaced_by: 9 } } }
export const Correction: Story = { args: { message: { ...mine, replaces: 5 } } }
export const NotReadYet: Story = { args: { message: { ...mine, reactions: [], waits: true } } }
export const LongName: Story = { args: { message: message(6, 'the one that looks after every translation into every language of the world', '05T08:33', 'Done.') } }
