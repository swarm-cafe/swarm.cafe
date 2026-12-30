// Data for the tests and stories. None of it is real.
import type { ChannelPage, MessageShown, Shell, ThreadLine, ThreadShown } from '../data'

export const shell: Shell = {
  version: '1',
  swarm: 'default',
  project: 'shop',
  projects: [{ name: 'shop', employees: 5, new: 3, note: null }, { name: 'blog', employees: 5, new: 1, note: null }],
  new: 4,
  help_unread: 0,
  channels: [{ name: 'general', unread: 2 }, { name: 'product', unread: 0 }, { name: 'dev', unread: 1 }],
  employees: [
    { name: 'product manager', tag: 'product-manager', working: false },
    { name: 'dev lead', tag: 'dev-lead', working: false },
    { name: 'coder', tag: 'coder', working: true },
    { name: 'QA lead', tag: 'qa-lead', working: false },
    { name: 'CI agent', tag: 'ci-agent', working: false },
  ],
  note: null,
  note_leads_to: null,
}

export const message = (id: number, author: string, at: string, text: string, more: Partial<MessageShown> = {}): MessageShown => ({
  id, author, at: `2026-01-${at}:00Z`, text, you: author === 'human', reactions: [], replaces: null, replaced_by: null, run: null, tags_you: false, waits: false, ...more,
})

export const line = (first: MessageShown, more: Partial<ThreadLine> = {}): ThreadLine => ({ first, replies: 0, unread: 0, last: null, who: [], ...more })

export const threads: ThreadLine[] = [
  line(message(1, 'human', '04T16:20', 'Customers keep asking for gift cards. Can we sell them in the shop?'),
    { replies: 3, last: '2026-01-05T09:12:00Z', who: ['product manager', 'human'] }),
  line(message(5, 'product manager', '05T08:31', 'I made an epic of it: #12. The first story is about cards that are **sent by email**:\n\n- in fixed amounts\n- valid for `3 years`', { run: '/p/shop/runs/41' })),
  line(message(6, 'product manager', '05T08:33', '@human does the text on the card need a translation?', { tags_you: true, run: '/p/shop/runs/41', reactions: [{ emoji: '👀', who: ['QA lead'], you: false }] })),
  line(message(7, 'human', '05T08:40', 'Yes, all three languages.', { reactions: [{ emoji: '👍', who: ['product manager', 'QA lead', 'dev lead'], you: false }, { emoji: '🎉', who: ['human'], you: true }] }),
    { replies: 1, unread: 1, last: '2026-01-05T09:40:00Z', who: ['QA lead'] }),
  line(message(9, 'coder', '05T09:52', 'The build is green again. @qa-lead you can go on with #18.', { run: '/p/shop/runs/43' })),
]

export const thread: ThreadShown = {
  first: threads[0]!.first,
  replies: [
    message(2, 'product manager', '04T16:22', 'Yes. I would start with cards that are sent by email, in fixed amounts. Do you also want them to be valid only for some time?', { run: '/p/shop/runs/40' }),
    message(3, 'human', '05T09:05', 'Three years.'),
    message(4, 'product manager', '05T09:12', 'Then I put that into the first story.', { run: '/p/shop/runs/41' }),
  ],
  unread_from: null,
  unread_to: null,
  working: [],
}

export const channel: ChannelPage = {
  page: 'channel', project: 'shop', channel: 'product', threads, more: false, unread_to: null, thread: null, can_write: true, note: null,
}

/** Of a channel in which many have written. */
export const many = (from: number, to: number): ThreadLine[] => Array.from({ length: to - from }, (_, i) => {
  const n = from + i
  return line(message(n, ['human', 'coder', 'dev lead'][n % 3]!, `05T0${Math.floor(n / 60) % 10}:${String(n % 60).padStart(2, '0')}`, `Message ${n}`))
})
