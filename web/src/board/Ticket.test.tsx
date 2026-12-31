import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { message } from '../chat/made-up'
import { epic, failed, failing, followUp, foundInCI, halted, happened, inCI, task, waits, withFindings } from './made-up'
import { Ticket } from './Ticket'

const opened = (more: Partial<ComponentProps<typeof Ticket>> = {}) =>
  render(<Ticket project="shop" ticket={epic} names={{}} highlighted={null} onClose={() => {}} {...more} />)
const section = (name: string | RegExp) => within(screen.getByRole('region', { name }))
afterEach(() => vi.restoreAllMocks())

test('it shows the text, the state, who works on it and what is below it', () => {
  opened()
  expect(screen.getByRole('complementary', { name: 'Epic #18' })).toBeTruthy()
  expect(screen.getByRole('heading', { name: 'Gift cards by email' })).toBeTruthy()
  expect(screen.getByText('A card never expires.')).toBeTruthy()
  expect([...document.querySelectorAll('.pill')].map(one => one.textContent)).toEqual(['In Progress', 'Ccoder', 'QAQA lead'])
  const stories = section(/^Stories/)
  expect(stories.getByRole('heading').textContent).toBe('Stories1 of 3')
  expect(stories.getAllByRole('link').map(one => one.getAttribute('href'))).toEqual(['/p/shop/tickets/19', '/p/shop/tickets/20', '/p/shop/tickets/21'])
})

test('a task leads to what it belongs to, and shows its rules and where it works', () => {
  opened({ ticket: task })
  expect(within(screen.getByRole('navigation', { name: 'Belongs to' })).getAllByRole('link').map(one => [one.textContent, one.getAttribute('href')])).toEqual([
    ['#18Gift cards by email', '/p/shop/tickets/18'], ['#21Redeem a gift card', '/p/shop/tickets/21']])
  expect(section('Rules').getByText('A code can be typed with small letters too')).toBeTruthy()
  expect([...document.querySelectorAll('.pill')].map(one => one.textContent)).toContain('web')
  expect(screen.queryByRole('region', { name: /^Stories|^Tasks/ })).toBeNull()
})

test('a review shows its result and its findings', async () => {
  opened({ ticket: task })
  const [approved, asked] = section('Reviews').getAllByRole('group')
  expect(approved!.querySelector('summary')?.textContent).toMatch(/dev lead approved it/)
  expect(asked!.querySelector('summary')?.textContent).toMatch(/QA lead asked for changes.*2 findings/)
  await userEvent.click(asked!.querySelector('summary')!)
  const findings = within(asked!).getAllByRole('listitem')
  expect(findings).toHaveLength(2)
  expect(findings[0]!.textContent).toMatch(/A code with small letters is refused.*shop\/codes.py:31.*Compare both/)
  expect(within(asked!).getByRole('link', { name: 'Run' }).getAttribute('href')).toBe('/p/shop/runs/52')
})

test('an epic lists what CI fixed itself, once there is something', () => {
  const { unmount } = opened({ ticket: inCI })
  const fixes = section('Fixed by CI').getAllByRole('listitem')
  expect(fixes.map(one => one.textContent)).toEqual(['An import was missing in shop/cards.py', 'The name of a test was misspelled'])
  unmount()
  opened()
  expect(screen.queryByRole('region', { name: 'Fixed by CI' })).toBeNull()
})

test('what happened and what was said is in one list, in the order of the time', () => {
  opened()
  const entries = [...screen.getByRole('region', { name: 'Activity' }).querySelectorAll('.happened, .message')].map(one => one.textContent)
  expect(entries).toHaveLength(6)
  expect(entries[0]).toMatch(/product manager wrote it/)
  expect(entries[1]).toMatch(/You said yes to it/)
  expect(entries[3]).toMatch(/our logo/)
  expect(entries[5]).toMatch(/#19 Buy a gift card is done/)
  const its = section('Activity')
  expect(its.getAllByRole('link', { name: 'Run' })[0]!.getAttribute('href')).toBe('/p/shop/runs/41')
  expect(its.getByRole('link', { name: '#19' }).getAttribute('href')).toBe('/p/shop/tickets/19')
})

test('a question is shown with its formatting, and a command in why something failed as code', () => {
  const history = [happened('05T09:00', null, 'You were asked', 4, 'Ben says:\n\n> It is wrong\n\nIs it, as in #12?'), happened('05T09:10', 'coder', "couldn't finish: `docker` isn't there, see #12", 5)]
  opened({ ticket: { ...epic, history, comments: [] } })
  const its = section('Activity')
  expect(its.getByText('It is wrong').closest('blockquote')).toBeTruthy()
  expect(its.getByText('docker').tagName).toBe('CODE')
  expect(its.getAllByRole('link', { name: '#12' })).toHaveLength(2)
})

test('what waits until the project runs comes last', () => {
  opened({ ticket: { ...epic, comments: [message(-1, 'human', '04T10:00', 'Later', { waits: true })] } })
  const entries = [...screen.getByRole('region', { name: 'Activity' }).querySelectorAll('.happened, .message')]
  expect(entries.at(-1)!.textContent).toMatch(/Later.*Will be read once shop runs/)
})

test('what it waits for is said, and stands out when it is you', () => {
  const { rerender } = opened({ ticket: waits })
  expect(screen.getByText('Waits for your answer').className).toContain('yours')
  rerender(<Ticket project="shop" ticket={{ ...waits, waits_for: 'Waits for the dev lead', waits_for_you: false }} names={{}} highlighted={null} onClose={() => {}} />)
  expect(screen.getByText('Waits for the dev lead').className).not.toContain('yours')
})

test('who works on an answer is said, and where nobody reads there is no box', () => {
  opened({ ticket: { ...epic, working: [{ employee: 'coder', run: '/p/shop/runs/9' }], can_write: false, note: 'Nobody works in shop any more, so you can only read here.' } })
  expect(screen.getByText(/is working on an answer/)).toBeTruthy()
  expect(screen.getByText(/you can only read here/)).toBeTruthy()
})

test('a comment has an address, and the page shows the one that it names', () => {
  const shows = vi.fn()
  Element.prototype.scrollIntoView = shows
  opened({ highlighted: 61, ticket: { ...epic, comments: [message(60, 'human', '05T08:40', 'Two', { replaced_by: 61 }), message(61, 'human', '05T08:41', 'Three', { replaces: 60 })] } })
  expect(shows.mock.contexts.map(one => (one as HTMLElement).dataset.message)).toEqual(['61'])
  expect(document.querySelector('.message.highlighted')?.textContent).toMatch(/Three/)
  expect(screen.getByRole('link', { name: 'the corrected message' }).getAttribute('href')).toBe('/p/shop/tickets/18?message=61')
})

test('your new comment comes into view, and what others do moves nothing', () => {
  const shows = vi.fn()
  Element.prototype.scrollIntoView = shows
  const { rerender } = opened()
  const now = (ticket: typeof epic) => rerender(<Ticket project="shop" ticket={ticket} names={{}} highlighted={null} onClose={() => {}} />)
  now({ ...epic, history: [...epic.history, happened('05T09:58', 'coder', 'is working on it', 7)] })
  now({ ...epic, comments: [...epic.comments, message(62, 'coder', '05T09:58', 'I use it')] })
  expect(shows).not.toHaveBeenCalled()
  now({ ...epic, comments: [...epic.comments, message(62, 'coder', '05T09:58', 'I use it'), message(63, 'human', '05T09:59', 'Good')] })
  expect(shows.mock.contexts.map(one => (one as HTMLElement).dataset.message)).toEqual(['63'])
})

test('what CI found is shown as a review, with what fixes it and what is still open', () => {
  opened({ ticket: foundInCI })
  const found = section('Reviews').getAllByRole('group').at(-1)!
  expect(found.querySelector('summary')?.textContent).toMatch(/CI agent found something to fix in CI.*3 findings/)
  expect([...found.querySelectorAll('.stands')].map(one => [one.textContent, one.classList.contains('open')])).toEqual([
    ['Fixed in #47', false], ['Still open. #48 fixes it', true], ['Still open. No task fixes it yet', true]])
  expect(within(found).getByRole('link', { name: '#48', hidden: true }).getAttribute('href')).toBe('/p/shop/tickets/48')
})

test('a follow-up says what it fixes', () => {
  opened({ ticket: followUp })
  const [finding, ...others] = section('What it fixes').getAllByRole('listitem')
  expect(others).toEqual([])
  expect(finding!.textContent).toBe('The email has no text for screen readers.shop/emails.pyDescribe the picture.')
})

test('an epic shows what is open and comes from no review', () => {
  const { unmount } = opened({ ticket: withFindings })
  const its = section('Findings')
  expect(its.getAllByRole('listitem').map(one => one.querySelector('.stands.open')?.textContent)).toEqual(['Still open. #49 fixes it', 'Still open. No task fixes it yet'])
  expect(its.getByRole('link', { name: '#49' }).getAttribute('href')).toBe('/p/shop/tickets/49')
  unmount()
  opened()
  expect(screen.queryByRole('region', { name: /^Findings|^What it fixes/ })).toBeNull()
})

test('what failed last is said, with the way to all of it and to its run', () => {
  const { rerender } = opened({ ticket: failing })
  const its = () => within(screen.getByRole('group', { name: 'What failed last' }))
  expect(screen.getByText(/KeyError: 'ab12'/).tagName).toBe('PRE')
  expect(its().getByRole('link', { name: 'Run' }).getAttribute('href')).toBe('/p/shop/runs/54')
  expect(its().queryByRole('link', { name: 'Show all of it' })).toBeNull()
  const show = (ticket: typeof epic) => rerender(<Ticket project="shop" ticket={ticket} names={{}} highlighted={null} onClose={() => {}} />)
  show({ ...failing, failed: { ...failed, all_output: 91, run: null } })
  expect(its().getByRole('link', { name: 'Show all of it' }).getAttribute('href')).toBe('/api/output?run=%2Fp%2Fshop%2Ftickets%2F42&line=91&part=output')
  expect(its().queryByRole('link', { name: 'Run' })).toBeNull()
  show(task)
  expect(screen.queryByRole('group', { name: 'What failed last' })).toBeNull()
})

test('what failed last shows its end, also when its font comes later', async () => {
  let height = 840
  vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
  let come = () => {}
  vi.spyOn(document.fonts, 'ready', 'get').mockReturnValue(new Promise(done => { come = () => done(document.fonts) }))
  opened({ ticket: failing })
  const output = screen.getByText(/KeyError: 'ab12'/)
  expect(output.scrollTop).toBe(840)
  height = 841
  come()
  await waitFor(() => expect(output.scrollTop).toBe(841))
})

test('a note is in the history with its formatting, and a long one can be had whole', () => {
  const note = { ...happened('05T09:30', 'coder', 'attached a note', 54, 'Saved in **capitals**, for #45'), all_note: 88 }
  opened({ ticket: { ...task, history: [...task.history, note] } })
  const line = document.querySelector('.noted')!.closest<HTMLElement>('.happened')!
  expect(line.textContent).toMatch(/coder attached a note/)
  expect(line.querySelector('strong')?.textContent).toBe('capitals')
  expect(within(line).getByRole('link', { name: '#45' }).getAttribute('href')).toBe('/p/shop/tickets/45')
  expect(within(line).getByRole('link', { name: 'Show all of it' }).getAttribute('href')).toBe('/api/output?run=%2Fp%2Fshop%2Ftickets%2F42&line=88&part=text')
})

test('that the work is halted is said beside whose it is', () => {
  opened({ ticket: halted })
  expect(screen.getByText('coder is halted on it').className).toBe('waits ')
  expect([...document.querySelectorAll('.pill')].map(one => one.textContent)).toContain('Ccoder')
})
