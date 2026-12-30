import { act, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { setNow } from '../now'
import { Importing } from './Importing'
import { asks, failed, importing, ready } from './made-up'

beforeEach(() => setNow(new Date('2026-01-05T10:00:00Z')))
afterEach(() => setNow(null))
const names = { assistant: null }
const box = <textarea aria-label="Your answer" />

test('each step says whether it is done, and that of the agent leads to its run', () => {
  render(<Importing page={importing} names={names} box={box} />)
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Importing bakery')
  expect(screen.getByText('2 min')).toBeTruthy()
  const steps = screen.getAllByRole('listitem')
  expect(steps.map(one => within(one).getByRole('img').getAttribute('aria-label'))).toEqual(['Done', 'Done', 'Now', 'Later'])
  expect(steps[2]!.textContent).toContain('Trying npm test')
  expect(within(steps[2]!).getByRole('link', { name: 'Watch' }).getAttribute('href')).toBe('/p/bakery/runs/import-1')
  expect(screen.getByText(/You can close this page/)).toBeTruthy()
  expect(screen.queryByRole('textbox')).toBeNull()
})

test('the time goes on while nothing arrives', () => {
  vi.useFakeTimers()
  try {
    render(<Importing page={importing} names={names} box={box} />)
    setNow(new Date('2026-01-05T10:01:00Z'))
    act(() => { vi.advanceTimersByTime(60_000) })
    expect(screen.getByText('3 min')).toBeTruthy()
  } finally {
    vi.useRealTimers()
  }
})

test('its question comes with a box for your answer', () => {
  render(<Importing page={asks} names={names} box={box} />)
  expect(screen.getByRole('article').textContent).toContain('ffmpeg')
  expect(screen.getByRole('textbox', { name: 'Your answer' })).toBeTruthy()
  expect(screen.queryByText(/You can close this page/)).toBeNull()
})

test('one that is ready leads to the project, and one that failed says why', () => {
  const { rerender } = render(<Importing page={ready} names={names} box={box} />)
  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('bakery is ready')
  expect(screen.getByRole('link', { name: 'Open bakery' }).getAttribute('href')).toBe('/p/bakery/channels/general')
  rerender(<Importing page={failed} names={names} box={box} />)
  expect(screen.getByRole('alert').textContent).toContain("can't be reached")
  expect(screen.queryByRole('link', { name: 'Open bakery' })).toBeNull()
})
