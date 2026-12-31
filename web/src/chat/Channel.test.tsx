import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { ChannelPage } from '../data'
import { setNow } from '../now'
import { Channel } from './Channel'
import { channel, line, many, message, threads } from './made-up'

let height = 1000 // of everything in the list. Its window is 300 high
beforeEach(() => {
  setNow(new Date('2026-01-05T10:00:00Z'))
  height = 1000
  vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
  vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(300)
})
afterEach(() => { setNow(null); vi.restoreAllMocks() })

const shown = (page: Partial<ChannelPage> = {}, onOlder = vi.fn()) => {
  const all = (more: Partial<ChannelPage>) => <Channel page={{ ...channel, ...more }} names={{}} highlighted={null} onOlder={onOlder} />
  const { rerender } = render(all(page))
  const list = screen.getByTestId('messages')
  return { list, onOlder, then: (more: Partial<ChannelPage>) => rerender(all(more)), scrolls: (to: number) => { list.scrollTop = to; fireEvent.scroll(list) } }
}

test('messages are separated by days, and say how many replies they have', () => {
  shown()
  expect(screen.getAllByRole('separator').map(day => day.textContent)).toEqual(['Yesterday', 'Today'])
  const replies = screen.getByRole('link', { name: /3 replies/ })
  expect(replies.getAttribute('href')).toBe('/p/shop/channels/product/1')
  expect(replies.textContent).toContain('48 min ago')
  expect(screen.getByRole('link', { name: /1 reply/ }).textContent).toContain('1 new')
})

test('the opened thread is marked', () => {
  const { then } = shown()
  expect(document.querySelector('.message.opened')).toBeNull()
  then({ thread: { first: threads[0]!.first, replies: [], unread_from: null, unread_to: null, working: [] } })
  expect(document.querySelector('.message.opened')!.textContent).toContain('gift cards')
})

test('it begins at the end and stays there with new messages', () => {
  const { list, then } = shown({ threads: many(1, 20) })
  expect(list.scrollTop).toBe(1000)
  height = 1100
  then({ threads: many(1, 21) })
  expect(list.scrollTop).toBe(1100)
})

test('a new message does not move what you read, but is announced', async () => {
  const { list, then, scrolls } = shown({ threads: many(1, 20) })
  scrolls(200)
  height = 1100
  then({ threads: [...many(1, 20), line(message(20, 'coder', '05T09:00', 'New'))] })
  expect(list.scrollTop).toBe(200)
  await userEvent.click(screen.getByRole('button', { name: /New messages/ }))
  expect(list.scrollTop).toBe(1100)
  expect(screen.queryByRole('button', { name: /New messages/ })).toBeNull()
})

test('your own message brings you to the end', () => {
  const { list, then, scrolls } = shown({ threads: many(1, 20) })
  scrolls(200)
  height = 1100
  then({ threads: [...many(1, 20), line(message(20, 'human', '05T09:00', 'New'))] })
  expect(list.scrollTop).toBe(1100)
})

test('older messages are loaded at the top, once, and what you read stays where it is', () => {
  const { list, then, onOlder, scrolls } = shown({ threads: many(20, 30), more: true })
  scrolls(50)
  scrolls(40)
  expect(onOlder.mock.calls).toEqual([[20]])
  height = 2500
  then({ threads: many(10, 30), more: true })
  expect(list.scrollTop).toBe(40 + 1500)
  scrolls(30)
  expect(onOlder.mock.calls).toEqual([[20], [10]])
  then({ threads: many(1, 30), more: false })
  scrolls(0)
  expect(onOlder).toHaveBeenCalledTimes(2)
  expect(screen.getByText('This is where #product begins.')).toBeTruthy()
})

test('an empty channel says so, and a note is shown', () => {
  shown({ threads: [], can_write: false, note: 'Nobody works in shop yet.' })
  expect(screen.getByText('Nobody has written here yet.')).toBeTruthy()
  expect(screen.getByText('Nobody works in shop yet.')).toBeTruthy()
})

test('what came while the tab was away is there without moving anything twice', () => {
  const { list } = shown()
  act(() => { fireEvent.scroll(list) })
  expect(screen.queryByRole('button', { name: /New messages/ })).toBeNull()
})
