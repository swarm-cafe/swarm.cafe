// Data for the tests and stories. None of it is real.
import { waits } from '../board/made-up'
import { message } from '../chat/made-up'
import type { ActivityPage, Item } from '../data'

export const item = (id: string, at: string, title: string, who: string | null, text: string, more: Partial<Item> = {}): Item => ({
  id, project: id.startsWith('-/') ? null : id.split('/')[0]!, kind: 'message', at: `2026-01-${at}:00Z`, title, who, text,
  new: false, waits_for: null, waits_for_you: false, opens: `/activity/${id}`, ...more,
})

export const items: Item[] = [
  item('shop/61', '05T09:30', 'Question on #22', 'product manager', 'Should an invoice show the tax for each item, or only the total?', { kind: 'ticket', new: true, waits_for: 'Waits for your answer', waits_for_you: true }),
  item('shop/58', '05T09:16', 'Thread in #product', 'product manager', 'Then this is the epic: Gift cards by email. Shall I start it?', { kind: 'ticket', new: true, waits_for: 'Waits for your yes', waits_for_you: true }),
  item('shop/55', '05T09:02', 'Mentioned you in #dev', 'dev lead', '@human the payment provider now has a test account. Do we use it?', { waits_for_you: true }),
  item('-/12', '05T08:50', 'Account', 'assistant', 'The sign-in for claude is refused since 08:49. Everybody who works with it is halted, in all projects.', { kind: 'account', waits_for: 'Waits for a new sign-in', waits_for_you: true }),
  item('shop/51', '05T08:41', 'Comment on #18', 'product manager', 'Yes, the template in #45 has it.', { new: true }),
  item('blog/9', '05T08:15', 'Thread in #general', 'product manager', 'The new editor is ready for you to try.', { new: true }),
  item('shop/ticket-31', '04T16:40', 'Epic', null, '#31 Reviews with photos', { kind: 'ticket', waits_for: 'Waits for your yes', waits_for_you: true }),
  item('shop/40', '04T15:10', 'Merged', null, '#12 Pay with Apple Pay', { kind: 'merged' }),
  item('shop/31', '02T11:00', 'Merged', null, '#9 Save the cart', { kind: 'merged' }),
]

export const activity: ActivityPage = { page: 'activity', items, more: false, opened: null, message: null, thread: null, ticket: null }

/** With the question on a ticket opened. */
export const question: ActivityPage = {
  ...activity, opened: 'shop/61', message: 61,
  ticket: {
    project: 'shop',
    ticket: { ...waits, history: [], comments: [message(61, 'product manager', '05T09:30', '@human should an invoice show the tax for each item, or only the total? I would show it for each item, because business customers need that.', { tags_you: true, run: '/p/shop/runs/61' })], unread_to: 61 },
  },
}

/** With a message that tags you opened, which nobody has answered. */
export const tag: ActivityPage = {
  ...activity, opened: 'shop/55', message: 55,
  thread: {
    project: 'shop', channel: 'dev', can_write: true, note: null,
    thread: { first: message(55, 'dev lead', '05T09:02', '@human the payment provider now has a test account. Do we use it?', { tags_you: true }), replies: [], unread_from: null, unread_to: 55, working: [] },
  },
}
