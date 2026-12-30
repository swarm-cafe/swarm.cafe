import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { expect, test, vi } from 'vitest'
import { Board } from './Board'
import { Card } from './Card'
import { board, card, every, waits } from './made-up'
import { nameOfState } from './StateSymbol'

const opened = (more: Partial<ComponentProps<typeof Board>> = {}) => render(<Board page={board} onLevel={() => {}} onMore={() => {}} {...more} />)
const columns = () => screen.getAllByRole('region').map(one => one.getAttribute('aria-label'))

test('each state with tickets is a column, and the others are listed in the last one', () => {
  opened()
  expect(columns()).toEqual(['Backlog', 'Ready For Implementation', 'Blocked', 'In Progress', 'Done', 'Empty'])
  expect(within(screen.getByRole('region', { name: 'Empty' })).getAllByRole('listitem').map(one => one.textContent)).toEqual(
    ['Product Review0', 'Code Review0', 'QA Review0', 'CI0', 'Release0', 'Cancelled0'])
  expect(within(screen.getByRole('region', { name: 'Done' })).getByRole('heading').textContent).toBe('Done5') // also those that aren't there
})

test('without an empty state there is no such column', () => {
  opened({ page: every })
  expect(columns()).toEqual(every.columns.map(({ state }) => nameOfState(state)))
})

test('a card shows its title, who works on it, what it waits for and how much of it is done', () => {
  opened()
  const waiting = screen.getByRole('link', { name: /Reviews with photos/ })
  expect(waiting.getAttribute('href')).toBe('/p/shop/board/epics/31')
  expect(waiting.querySelector('.avatar')?.textContent).toBe('PM')
  expect(within(waiting).getByText('Waits for your yes').className).toContain('yours')
  expect(within(waiting).getByLabelText('3 comments')).toBeTruthy()
  expect(within(screen.getByRole('link', { name: /Discount codes/ })).getByText(/Waits for the product manager/).className).not.toContain('yours')
  const half = screen.getByRole('link', { name: /Invoices/ })
  expect(within(half).getByText('2 of 4')).toBeTruthy()
  expect(half.querySelector('progress')).toMatchObject({ value: 2, max: 4 })
})

test('a card has the pictures of three who work on it, and says how many more there are', () => {
  const pictures = (who: string[]) => {
    const { container, unmount } = render(<Card page={board} card={card(18, 'Gift cards', 'in_progress', { who })} />)
    const its = container.querySelector('.who')!
    const found = [its.getAttribute('title'), ...[...its.children].map(one => one.textContent)]
    unmount()
    return found
  }
  expect(pictures(['coder', 'QA lead', 'dev lead'])).toEqual(['coder, QA lead, dev lead', 'C', 'QA', 'DL'])
  expect(pictures(['coder', 'QA lead', 'dev lead', 'CI agent'])).toEqual(['coder, QA lead, dev lead, CI agent', 'C', 'QA', 'DL', '+1'])
})

test('the opened ticket is marked, and the others stay where they are', () => {
  const { rerender } = opened()
  const before = columns()
  rerender(<Board page={{ ...board, ticket: waits }} onLevel={() => {}} onMore={() => {}} />)
  expect(screen.getByRole('link', { current: true }).textContent).toMatch(/Invoices/)
  expect(columns()).toEqual(before)
})

test('the level is switched, and more finished ones are asked for', async () => {
  const onLevel = vi.fn(), onMore = vi.fn()
  opened({ onLevel, onMore })
  expect(screen.getByRole('button', { name: 'Epics' }).getAttribute('aria-pressed')).toBe('true')
  await userEvent.click(screen.getByRole('button', { name: 'Tasks' }))
  expect(onLevel).toHaveBeenCalledWith('tasks')
  await userEvent.click(screen.getByRole('button', { name: 'Show 4 more' }))
  expect(onMore).toHaveBeenCalledWith('done', 5)
})

test('a board without tickets says so', () => {
  opened({ page: { ...board, columns: [] } })
  expect(screen.getByText(/There are no epics yet/)).toBeTruthy()
})
