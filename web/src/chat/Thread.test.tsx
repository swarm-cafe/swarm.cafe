import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import type { ThreadShown } from '../data'
import { Thread } from './Thread'
import { channel, thread } from './made-up'

const all = (more: Partial<ThreadShown> = {}, highlighted: number | null = null, onClose = () => {}) =>
  <Thread page={channel} thread={{ ...thread, ...more }} names={{}} highlighted={highlighted} onClose={onClose} />

test('it has the first message, how many replies there are, and each of them', () => {
  render(all())
  const pane = screen.getByRole('complementary', { name: 'Thread' })
  expect(within(pane).getAllByRole('article').map(one => one.dataset.message)).toEqual(['1', '2', '3', '4'])
  expect(screen.getByRole('separator', { name: '3 replies' })).toBeTruthy()
})

test('who is working on an answer is under it, with the run', () => {
  const { rerender } = render(all({ working: [{ employee: 'QA lead', run: '/p/shop/runs/3' }, { employee: 'coder', run: '/p/shop/runs/4' }] }))
  expect(screen.getByText(/working on an answer/).textContent).toBe('QA lead and coder are working on an answer')
  expect(screen.getByRole('link', { name: 'QA lead' }).getAttribute('href')).toBe('/p/shop/runs/3')
  rerender(all({ working: [{ employee: 'coder', run: '/p/shop/runs/4' }] }))
  expect(screen.getByText(/working on an answer/).textContent).toBe('coder is working on an answer')
  rerender(all())
  expect(screen.queryByText(/working on an answer/)).toBeNull()
})

test('the line above what is new stays after it was marked as read', () => {
  const { rerender } = render(all({ unread_from: 3, unread_to: 4 }))
  const line = () => screen.getByRole('separator', { name: 'New' }).nextElementSibling as HTMLElement
  expect(line().dataset.message).toBe('3')
  rerender(all())
  expect(line().dataset.message).toBe('3')
})

test('a message that the address names is highlighted', () => {
  const into = Element.prototype.scrollIntoView = vi.fn()
  render(all({}, 3))
  expect(document.querySelector<HTMLElement>('.message.highlighted')!.dataset.message).toBe('3')
  expect(into).toHaveBeenCalledTimes(1)
})

test('its button closes it', async () => {
  const onClose = vi.fn()
  render(all({}, null, onClose))
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(onClose).toHaveBeenCalledTimes(1)
})
