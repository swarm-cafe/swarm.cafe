// Data for the tests and stories. None of it is real.
import { line } from '../board/made-up'
import type { EmployeePage, RunPage, RunShown, SaidShown } from '../data'

export const run = (id: number | string, what: string, started: string | null, ended: string | null = null, more: Partial<RunShown> = {}): RunShown => ({
  run: `/p/shop/runs/${id}`, what, ticket: null, started: started && `2026-01-${started}:00Z`, ended: ended && `2026-01-${ended}:00Z`, how: ended === null ? null : 'finished', ...more,
})

export const said = (line: number, kind: SaidShown['kind'], text: string, more: Partial<SaidShown> = {}): SaidShown =>
  ({ kind, line, text, at: null, all_text: null, tool: null, output: null, all_output: null, output_below: false, failed: false, ...more })
export const tool = (line: number, tool: string, text: string, output: string | null, more: Partial<SaidShown> = {}) => said(line, 'tool', text, { tool, output, ...more })

export const building: RunPage = {
  page: 'run', project: 'shop', who: 'coder', employee: true, goes_on: true, model: 'opus', effort: 'high', more: false, most: 500, note: null,
  its: run(43, 'builds', '05T09:48', null, { ticket: line(46, 'task', 'Send the email after payment', 'in_progress') }),
  said: [
    said(1, 'text', 'I’ll look at how the shop sends its other emails first.'),
    tool(2, 'Read src/payment/done.ts', 'file_path: src/payment/done.ts', '1\texport async function done(order: Order) {\n2\t  await sendReceipt(order)\n3\t}'),
    said(4, 'text', 'The order email is sent as soon as the payment is confirmed. The gift card belongs in the same place, so it can’t be sent for a payment that fails:\n\n- `done.ts` sends it\n- `gift-card.ts` is the **email** itself'),
    tool(5, 'Edit src/payment/done.ts', '- }\n+   if (order.giftCard) {\n+     await sendGiftCard(order.giftCard)\n+   }\n+ }', 'The file has been changed.'),
    tool(7, 'Write src/mail/gift-card.ts', '+ export const giftCard = 1', ''),
    tool(9, 'Run npm test -- gift-card', 'npm test -- gift-card', '✓ sends the card after the payment\n✓ sends nothing when the payment fails\n\n2 passed'),
    said(11, 'text', 'Both tests pass. Now the whole check.'),
    tool(12, 'Run swarm check', 'swarm check', null),
  ],
}

export const finished: RunPage = {
  ...building, goes_on: false, more: true,
  its: run(41, 'worked on', '05T08:20', '05T08:38', { ticket: line(45, 'task', 'The template of the email', 'done'), how: 'failed' }),
  said: [
    said(1, 'raw', 'npm warn deprecated glob@7.2.3: this version is not supported any more'),
    tool(2, 'Run npm test', 'npm test', 'Error: connect ECONNREFUSED 127.0.0.1:5432', { failed: true }),
    said(3, 'end', 'It was stopped: the usage limit is reached', { at: '2026-01-05T08:25:00Z' }),
    said(4, 'again', 'It goes on', { at: '2026-01-05T08:30:00Z' }),
    tool(5, 'Run cat build.log', 'cat build.log', 'building…\n'.repeat(8), { all_output: 700 }),
    said(6, 'end', 'It couldn\'t finish: the time was up after 60 minutes', { at: '2026-01-05T08:38:00Z' }),
  ],
}

export const coder: EmployeePage = {
  page: 'employee', project: 'shop', name: 'coder', role: 'coder', does: 'Builds the tasks', model: 'opus', effort: 'high', channels: ['general', 'dev'], note: null,
  now: [building.its],
  before: [
    run(42, 'worked on', '05T09:20', '05T09:38', { ticket: line(42, 'task', 'Codes that nobody can guess', 'done') }),
    finished.its,
    run(40, 'answered in #dev', '05T08:02', '05T08:03'),
    run(39, 'worked on', '04T15:00', '04T16:05', { ticket: line(41, 'task', 'Table for gift cards', 'code_review'), how: 'stopped' }),
  ],
}
