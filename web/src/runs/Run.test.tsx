import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { RunPage } from '../data'
import { setNow } from '../now'
import { building, finished, said, tool } from './made-up'
import { Run } from './Run'

let height = 1000 // of everything in the list. Its window is 300 high
beforeEach(() => {
  setNow(new Date('2026-01-05T10:00:00Z'))
  height = 1000
  vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(300)
})
afterEach(() => { setNow(null); vi.restoreAllMocks() })

const shown = (page: Partial<RunPage> = {}, onMore = vi.fn()) => {
  const all = (more: Partial<RunPage>) => <Run page={{ ...building, ...more }} names={{}} onMore={onMore} />
  const { rerender } = render(all(page))
  const list = screen.getByTestId('said')
  return { list, onMore, then: (more: Partial<RunPage>) => rerender(all(more)), scrolls: (to: number) => { list.scrollTop = to; fireEvent.scroll(list) } }
}
const more = [...building.said, said(20, 'text', 'It passes.')]

test('it says who does what, and for how long', () => {
  shown()
  const head = document.querySelector('.pane-head')!
  expect(head.textContent).toContain('builds #46 Send the email after payment')
  expect(head.textContent).toContain('Opus, high effort')
  expect(head.textContent).toContain('Live · 12 min')
  expect(screen.getByRole('link', { name: 'coder' }).getAttribute('href')).toBe('/p/shop/employees/coder')
  expect(screen.getByRole('link', { name: '#46 Send the email after payment' }).getAttribute('href')).toBe('/p/shop/tickets/46')
})

test('one that has ended says when, and why', () => {
  shown(finished)
  expect(document.querySelector('.pane-head')!.textContent).toMatch(/Failed · .*8:20.* · 18 min/)
  expect(screen.queryByText(/Live/)).toBeNull()
  expect(screen.getByText(/the time was up/)).toBeTruthy()
  expect(screen.getByText(/npm warn deprecated/).tagName).toBe('PRE')
})

test('texts are formatted, and a line that cannot be read is not', () => {
  shown({ said: [said(1, 'text', 'It is **done**'), said(2, 'raw', '**raw**')] })
  expect(screen.getByText('done').tagName).toBe('STRONG')
  expect(screen.getByText('**raw**')).toBeTruthy()
})

test('a long text has a link to all of it', () => {
  shown({ said: [said(1, 'text', 'A lot', { all_text: 1 })] })
  expect(screen.getByRole('link', { name: 'Show all of it' }).getAttribute('href')).toBe('/api/output?run=%2Fp%2Fshop%2Fruns%2F43&line=1&part=text')
})

test('it follows the end', () => {
  const { list, then } = shown()
  expect(list.scrollTop).toBe(1000)
  height = 1100
  then({ said: more })
  expect(list.scrollTop).toBe(1100)
})

test('until you scroll up', async () => {
  const { list, then, scrolls } = shown()
  scrolls(200)
  height = 1100
  then({ said: more })
  expect(list.scrollTop).toBe(200)
  await userEvent.click(screen.getByRole('button', { name: /^To the end/ }))
  expect(list.scrollTop).toBe(1100)
  height = 1200
  then({ said: [...more, tool(21, 'Run ls', 'ls', null)] })
  expect(list.scrollTop).toBe(1200)
})

test('the way to the end is there too when only the last entry has grown', () => {
  const { then, scrolls } = shown()
  scrolls(200)
  then({})
  expect(screen.queryByRole('button', { name: /^To the end/ })).toBeNull()
  then({ said: [...building.said.slice(0, -1), { ...building.said.at(-1)!, output: 'It passes.' }] })
  expect(screen.getByRole('button', { name: /^To the end/ })).toBeTruthy()
})

test('the time goes on while nothing arrives', () => {
  vi.useFakeTimers()
  try {
    shown()
    setNow(new Date('2026-01-05T10:01:00Z'))
    act(() => { vi.advanceTimersByTime(60_000) })
    expect(document.querySelector('.pane-head')!.textContent).toContain('Live · 13 min')
  } finally {
    vi.useRealTimers()
  }
})

test('or open a tool whose output is long', () => {
  const { list, then } = shown()
  list.scrollTop = 700
  height = 1500
  const row = list.querySelector('details')!
  row.open = true
  fireEvent(row, new Event('toggle'))
  height = 1600
  then({ said: more })
  expect(list.scrollTop).toBe(700)
})

test('earlier ones come on demand', async () => {
  const { onMore, then } = shown({ more: true, most: 2 })
  const earlier = screen.getByRole('button', { name: 'Show earlier ones' })
  await userEvent.click(earlier)
  expect(onMore).toHaveBeenLastCalledWith(building.said.length + 500) // it has grown since
  then({ more: true, most: 1000 }) // few came, since their lines are large
  await userEvent.click(earlier)
  expect(onMore).toHaveBeenLastCalledWith(1500)
})

test('a run without a record says why, and one that has just begun too', () => {
  const { then } = shown({ said: [], goes_on: false, note: 'The record of this run is gone.' })
  expect(screen.getByText('The record of this run is gone.')).toBeTruthy()
  then({ said: [] })
  expect(screen.getByText('It has just begun.')).toBeTruthy()
})

test('who is no employee has no page', () => {
  shown({ who: 'An agent', employee: false, its: { ...building.its, what: 'imports shop', ticket: null, started: null } })
  expect(document.querySelector('.pane-head a')).toBeNull()
  expect(document.querySelector('.pane-head')!.textContent).toMatch(/^An agent ?imports shop.*Live$/)
})
