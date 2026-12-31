// Data for the tests and stories. None of it is real.
import { message } from '../chat/made-up'
import type { BoardPage, Card, Column, FailedLast, Happened, ReviewShown, StateName, TicketLine, TicketShown } from '../data'

export const card = (id: number, title: string, state: StateName, more: Partial<Card> = {}): Card =>
  ({ id, title, state, who: [], waits_for: null, waits_for_you: false, done: 0, children: 0, comments: 0, ...more })

export const column = (state: StateName, cards: Card[], more = 0): Column => ({ state, cards, more })

export const board: BoardPage = {
  page: 'board', project: 'shop', level: 'epics', ticket: null,
  columns: [
    column('backlog', [
      card(31, 'Reviews with photos', 'backlog', { who: ['product manager'], waits_for: 'Waits for your yes', waits_for_you: true, comments: 3 }),
      card(34, 'Discount codes', 'backlog', { waits_for: 'Waits for the product manager' }),
    ]),
    column('ready', [card(27, 'Search that forgives typos', 'ready', { waits_for: 'Waits for a free coder' })]),
    column('blocked', [card(22, 'Invoices as PDF', 'blocked', { waits_for: 'Waits for your answer', waits_for_you: true, done: 2, children: 4 })]),
    column('in_progress', [
      card(18, 'Gift cards by email', 'in_progress', { who: ['coder', 'QA lead'], done: 1, children: 3, comments: 2 }),
      card(25, 'Order again with one click', 'in_progress', { waits_for: 'Waits for #46', children: 2 }),
    ]),
    column('done', [card(12, 'Pay by card', 'done', { done: 3, children: 3 })], 4),
  ],
  empty: ['product_review', 'code_review', 'qa_review', 'ci', 'release', 'cancelled'],
}

export const line = (id: number, level: TicketLine['level'], title: string, state: StateName, who: string[] = []): TicketLine => ({ id, level, title, state, who })

export const happened = (at: string, who: string | null, text: string, run: number | null = null, note: string | null = null): Happened =>
  ({ at: `2026-01-${at}:00Z`, who, text, run: run === null ? null : `/p/shop/runs/${run}`, note, all_note: null })

export const review: ReviewShown = {
  id: 90, who: 'QA lead', at: '2026-01-05T09:20:00Z', approved: false, from_ci: false, text: null, run: '/p/shop/runs/52',
  findings: [
    { what: 'A code with small letters is refused.', place: 'shop/codes.py:31', fix: 'Compare both in capital letters.', how: null, is_open: false },
    { what: 'The message for a used card is missing.', place: 'the checkout', fix: 'Say when it was used.', how: null, is_open: false },
  ],
}

export const foundByCI: ReviewShown = {
  id: 97, who: 'CI agent', at: '2026-01-05T10:40:00Z', approved: false, from_ci: true, text: null, run: '/p/shop/runs/56',
  findings: [
    { what: 'A card can be used twice when two orders come at once.', place: 'shop/cards.py:58', fix: 'Lock the card while an order is saved.', how: 'Fixed in #47', is_open: false },
    { what: 'The email has no text for screen readers.', place: 'shop/emails.py', fix: 'Describe the picture.', how: 'Still open. #48 fixes it', is_open: true },
    { what: 'The suite needs 40 seconds more than before.', place: 'tests/test_cards.py', fix: 'Make the cards once for all tests.', how: 'Still open. No task fixes it yet', is_open: true },
  ],
}

export const failed: FailedLast = {
  kind: 'check', at: '2026-01-05T09:40:00Z', all_output: null, run: '/p/shop/runs/54',
  output: "tests/test_codes.py::test_small_letters FAILED\n\n>       assert redeem('ab12') == 25\nE       KeyError: 'ab12'\n\nshop/codes.py:31: KeyError\n1 failed, 118 passed in 4.2s",
}

export const epic: TicketShown = {
  id: 18, level: 'epic', title: 'Gift cards by email', state: 'in_progress', who: ['coder', 'QA lead'], waits_for: null, waits_for_you: false, failed: null, repository: null,
  text: 'Customers buy a gift card in the shop, and it is sent by email to whoever it is for.\n\n- The amounts are 10, 25, 50 and 100 euros.\n- A card never expires.\n- It can be used for several orders, until nothing is left on it.',
  rules: [], parents: [], fixes: [], findings: [],
  children: [line(19, 'story', 'Buy a gift card', 'done'), line(20, 'story', 'Send the card by email', 'in_progress', ['coder']), line(21, 'story', 'Redeem a gift card', 'ready')],
  reviews: [], small_fixes: [],
  history: [
    happened('04T16:30', 'product manager', 'wrote it', 41),
    happened('04T16:41', 'You', 'said yes to it'),
    happened('05T08:20', 'product manager', 'compared it with main, and the work on it began', 42),
    happened('05T09:55', null, '#19 Buy a gift card is done'),
  ],
  comments: [
    message(60, 'human', '05T08:40', 'Can the card have our logo on it?'),
    message(61, 'product manager', '05T08:41', 'Yes, the template in #45 has it.', { run: '/p/shop/runs/43' }),
  ],
  unread_to: null, working: [], can_write: true, note: null,
}

export const inCI: TicketShown = {
  ...epic,
  state: 'ci', who: ['CI agent'], children: epic.children.map(one => ({ ...one, state: 'done', who: [] })),
  reviews: [{ ...review, id: 95, who: 'product manager', approved: true, findings: [], text: 'It does what the stories say.' }],
  small_fixes: ['An import was missing in `shop/cards.py`', 'The name of a test was misspelled'],
  history: [...epic.history, happened('05T10:20', 'QA lead', "approved it, and it's tested in CI next", 55), happened('05T10:21', 'CI agent', 'is working on it', 56)],
}

export const task: TicketShown = {
  ...epic,
  id: 42, level: 'task', title: 'Check the code of a gift card', state: 'in_progress', who: ['coder'], repository: 'web',
  text: 'Add `redeem` to the basket. It refuses a card on which nothing is left.',
  rules: [{ number: 2, text: 'A code can be typed with small letters too' }],
  parents: [line(18, 'epic', 'Gift cards by email', 'in_progress'), line(21, 'story', 'Redeem a gift card', 'in_progress')],
  children: [],
  reviews: [{ ...review, id: 80, who: 'dev lead', approved: true, findings: [], text: 'Easy to read.' }, review],
  history: [
    happened('05T08:50', 'dev lead', 'planned it', 50),
    happened('05T08:52', 'coder', 'began to build it', 51),
    happened('05T09:05', 'coder', 'finished building it', 51),
    happened('05T09:12', 'dev lead', 'approved the code', 53),
    happened('05T09:20', 'QA lead', 'asked for changes', 52),
    happened('05T09:21', 'coder', 'is working on it', 54),
  ],
  comments: [],
}

/** Built again after a review, and its check failed. */
export const failing: TicketShown = {
  ...task,
  failed,
  history: [...task.history, happened('05T09:30', 'coder', 'attached a note', 54, 'The codes are saved in **capital letters**, see `shop/codes.py`. #45 relies on that.')],
}

export const foundInCI: TicketShown = {
  ...inCI,
  state: 'in_progress', who: ['coder'], waits_for: 'The swarm works on #48',
  children: [...inCI.children, line(47, 'task', 'Lock a card', 'done'), line(48, 'task', 'Describe the picture', 'release')],
  reviews: [...inCI.reviews, foundByCI], small_fixes: [],
  history: [...epic.history, happened('05T10:40', 'CI agent', 'found something to fix in CI', 56)],
}

/** It fixes what CI has found in the epic. */
export const followUp: TicketShown = {
  ...task,
  id: 48, title: 'Describe the picture', parents: [line(18, 'epic', 'Gift cards by email', 'in_progress')], rules: [], reviews: [],
  text: 'The picture in the email gets a text.',
  fixes: [{ ...foundByCI.findings[1]!, how: null, is_open: false }],
  history: [happened('05T10:50', 'dev lead', 'planned it', 57), happened('05T10:52', 'coder', 'is working on it', 58)],
}

/** Main has moved, and a colleague wants something on the merge request. */
export const withFindings: TicketShown = {
  ...epic,
  children: [...epic.children.map((one): TicketLine => ({ ...one, state: 'done', who: [] })), line(49, 'task', 'Bring main in', 'in_progress', ['coder'])],
  findings: [
    { what: 'There is a conflict with main', place: 'main at 4f2a91c', fix: 'Bring main in and solve the conflict', how: 'Still open. #49 fixes it', is_open: true },
    { what: 'mira: Please use the new logo in the email.', place: 'the merge request', fix: 'What the comment asks for', how: 'Still open. No task fixes it yet', is_open: true },
  ],
}

export const halted: TicketShown = {
  ...task, waits_for: 'coder is halted on it',
  history: [...task.history.slice(0, -1), happened('05T09:31', 'coder', 'was stopped', 54)],
}

export const waits: TicketShown = {
  ...epic,
  id: 22, title: 'Invoices as PDF', state: 'blocked', who: [], waits_for: 'Waits for your answer', waits_for_you: true,
  text: 'Every order has an invoice that can be downloaded.', children: [line(23, 'story', 'Download an invoice', 'blocked')],
  history: [happened('05T09:30', 'product manager', 'asked you', 61, 'Should an invoice show the tax for each item, or only the total?')], comments: [],
}

const STATES: StateName[] = ['backlog', 'ready', 'blocked', 'in_progress', 'product_review', 'code_review', 'qa_review', 'ci', 'release', 'done', 'cancelled']
/** One card in each state. */
export const every: BoardPage = { ...board, columns: STATES.map((state, at) => column(state, [card(at + 1, 'A ticket', state)])), empty: [] }

export const many: BoardPage = {
  ...board, level: 'tasks', empty: ['ready', 'blocked'],
  columns: ([['in_progress', 60], ['code_review', 60], ['qa_review', 60], ['done', 20]] as const).map(([state, count], place) =>
    column(state, Array.from({ length: count }, (_, at) => card(place * 60 + at + 1, `Task number ${at + 1}`, state, { who: at % 3 ? [] : ['coder'] })), state === 'done' ? 180 : 0)),
}
