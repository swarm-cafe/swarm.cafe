import { act, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { setNow } from '../now'
import { Employee } from './Employee'
import { coder } from './made-up'

beforeEach(() => setNow(new Date('2026-01-05T10:00:00Z')))
afterEach(() => setNow(null))

test('an employee has its role, its model, its channels and its runs', () => {
  render(<Employee page={coder} />)
  expect(screen.getByRole('heading', { name: 'coder' })).toBeTruthy()
  expect(screen.getByText('Builds the tasks · Opus, high effort')).toBeTruthy() // its role is its name
  expect(screen.getByRole('link', { name: '# dev' }).getAttribute('href')).toBe('/p/shop/channels/dev')
  const now = screen.getByRole('region', { name: 'Now' })
  expect(now.textContent).toContain('Send the email after payment')
  expect(now.textContent).toContain('Task #46 · for 12 min')
  expect(within(now).getByRole('link').getAttribute('href')).toBe('/p/shop/runs/43')
  const before = within(screen.getByRole('region', { name: 'Before' })).getAllByRole('link')
  expect(before.map(one => one.getAttribute('href'))).toEqual(['/p/shop/runs/42', '/p/shop/runs/41', '/p/shop/runs/40', '/p/shop/runs/39'])
  expect(before[0]!.textContent).toMatch(/^#42 Codes that nobody can guess.*18 min$/)
  expect(before[1]!.textContent).toContain('failed')
  expect(before[2]!.textContent).toMatch(/^Answered in #dev/)
  expect(before[3]!.textContent).toMatch(/stopped.*Jan 4.*1 h 5 min/)
})

test('a name of its own has the role beside it, and who does nothing says so', () => {
  render(<Employee page={{ ...coder, name: 'Ada', now: [], before: [], channels: [], model: null, note: "Ada isn't in the team any more." }} />)
  expect(screen.getByText('coder · Builds the tasks')).toBeTruthy()
  expect(screen.getByText('Nothing right now.')).toBeTruthy()
  expect(screen.getByText("Ada isn't in the team any more.")).toBeTruthy()
  expect(screen.queryByRole('region', { name: 'Before' })).toBeNull()
  expect(screen.queryByRole('region', { name: 'Channels' })).toBeNull()
})

test('the time of what it does now goes on while nothing arrives', () => {
  vi.useFakeTimers()
  try {
    render(<Employee page={coder} />)
    setNow(new Date('2026-01-05T10:01:00Z'))
    act(() => { vi.advanceTimersByTime(60_000) })
    expect(screen.getByRole('region', { name: 'Now' }).textContent).toContain('for 13 min')
  } finally {
    vi.useRealTimers()
  }
})
