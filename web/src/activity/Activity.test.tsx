import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { shell } from '../chat/made-up'
import { setNow } from '../now'
import { Activity } from './Activity'
import { activity, item, items } from './made-up'

setNow(new Date('2026-01-05T10:00:00Z'))
const shows = (page = activity, several = true) => {
  const onMore = vi.fn()
  return { onMore, ...render(<Activity page={page} several={several} onMore={onMore} />) }
}
const links = () => screen.getAllByRole('link')

test('the made-up numbers beside Activity and the projects are those of the made-up list', () => {
  const isNew = items.filter(one => one.new)
  expect(shell.new).toBe(isNew.length)
  expect(shell.projects.map(one => one.new)).toEqual(shell.projects.map(({ name }) => isNew.filter(one => one.project === name).length))
})

test('each item leads to where it is opened, and says what is new and what waits for you', () => {
  shows()
  expect(links().map(one => one.getAttribute('href'))).toEqual(items.map(one => one.opens))
  const [question, , tag] = links() as [HTMLElement, HTMLElement, HTMLElement]
  expect(within(question).getByLabelText('new')).toBeTruthy()
  expect(within(question).getByText('Waits for your answer')).toBeTruthy()
  expect(within(tag).queryByLabelText('new')).toBeNull()
  expect(within(tag).getByText('Waits for your answer')).toBeTruthy() // also when it isn't new any more
})

test('the second tab has only what waits for you', async () => {
  shows({ ...activity, more: true })
  await userEvent.click(screen.getByRole('button', { name: 'Waits for you 5' }))
  expect(links().map(one => one.getAttribute('href'))).toEqual(items.filter(one => one.waits_for_you).map(one => one.opens))
  expect(screen.queryByRole('button', { name: 'Show older ones' })).toBeNull() // all of it is there already
})

test('older ones are there on demand', async () => {
  const { onMore } = shows({ ...activity, more: true })
  await userEvent.click(screen.getByRole('button', { name: 'Show older ones' }))
  expect(onMore).toHaveBeenCalledWith(items.length + 100)
})

test('the opened one is marked, and an empty list says so', async () => {
  const { unmount } = shows({ ...activity, opened: 'shop/55' })
  expect(screen.getByRole('link', { current: true }).getAttribute('href')).toBe('/activity/shop/55')
  unmount()
  shows({ ...activity, items: [] })
  expect(screen.getByText(/There is nothing for you yet/)).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Waits for you' }))
  expect(screen.getByText('Nothing waits for you.')).toBeTruthy()
})

test('the project is only named when there are several', () => {
  const one = { ...activity, items: [item('shop/1', '05T09:00', 'Thread in #dev', 'coder', 'Done')] }
  const { unmount } = shows(one)
  expect(screen.getByText('shop · Thread in #dev')).toBeTruthy()
  unmount()
  shows(one, false)
  expect(screen.getByText('Thread in #dev')).toBeTruthy()
})
