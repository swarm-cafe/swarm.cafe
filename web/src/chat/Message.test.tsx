import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Message } from './Message'
import { message } from './made-up'

const place = { project: 'shop', channel: 'dev', thread: 5 }
const about = (more: Partial<Parameters<typeof Message>[0]> = {}) =>
  ({ message: message(7, 'QA lead', '05T09:00', 'Tested'), place, names: {}, ...more })

test('it has who wrote it, when, the text and the reactions', () => {
  const { container } = render(<Message {...about({ message: message(7, 'human', '05T09:00', 'Tested', { reactions: [{ emoji: '👍', who: ['QA lead', 'human'], you: true }] }) })} />)
  expect(screen.getByText('You', { selector: '.author' })).toBeTruthy()
  expect(container.querySelector('time')!.dateTime).toBe('2026-01-05T09:00:00Z')
  const reaction = screen.getByTitle('QA lead, You')
  expect([reaction.textContent, reaction.className]).toEqual(['👍2', 'reaction mine'])
})

test('a second one of the same author right after leaves out the name', () => {
  render(<Message {...about({ goesOn: true })} />)
  expect(screen.queryByText('QA lead', { selector: '.author' })).toBeNull()
})

test('its address can be copied', async () => {
  const user = userEvent.setup()
  const { rerender } = render(<Message {...about()} />)
  await user.click(screen.getByRole('button', { name: 'Copy the link' }))
  expect(await navigator.clipboard.readText()).toBe(`${location.origin}/p/shop/channels/dev/5?message=7`)
  expect(screen.getByRole('button', { name: 'Copied' })).toBeTruthy()
  rerender(<Message key="other" {...about({ message: message(5, 'QA lead', '05T09:00', 'Tested') })} />)
  await user.click(screen.getByRole('button', { name: 'Copy the link' }))
  expect(await navigator.clipboard.readText()).toBe(`${location.origin}/p/shop/channels/dev/5`)
})

test('you can react with one of the usual emoji, or with any', async () => {
  const onReact = vi.fn()
  render(<Message {...about({ onReact })} />)
  await userEvent.click(screen.getByRole('button', { name: 'React with 👀' }))
  await userEvent.click(screen.getByRole('button', { name: 'Another reaction' }))
  await userEvent.type(screen.getByPlaceholderText('Search emoji'), 'rocket{Enter}')
  expect(onReact.mock.calls).toEqual([[7, '👀'], [7, '🚀']])
  expect(screen.queryByPlaceholderText('Search emoji')).toBeNull()
})

test('only your own message can be corrected, and only the latest', () => {
  const onCorrect = vi.fn()
  const mine = message(7, 'human', '05T09:00', 'Tested')
  const { rerender } = render(<Message {...about({ onCorrect })} />)
  const button = () => screen.queryByRole('button', { name: 'Correct' })
  expect(button()).toBeNull()
  rerender(<Message {...about({ onCorrect, message: mine })} />)
  expect(button()).toBeTruthy()
  rerender(<Message {...about({ onCorrect, message: { ...mine, replaced_by: 8 } })} />)
  expect(button()).toBeNull()
  rerender(<Message {...about({ onCorrect, message: { ...mine, waits: true } })} />)
  expect(button()).toBeNull()
})

test('a corrected one leads to the new one, and the new one says so', () => {
  const { rerender } = render(<Message {...about({ message: message(5, 'human', '05T09:00', 'Helo', { replaced_by: 8 }) })} />)
  expect(screen.getByRole('link', { name: 'the corrected message' }).getAttribute('href')).toBe('/p/shop/channels/dev/5?message=8')
  rerender(<Message {...about({ message: message(8, 'human', '05T09:00', 'Hello', { replaces: 5 }) })} />)
  expect(screen.getByRole('link', { name: 'an earlier message' }).getAttribute('href')).toBe('/p/shop/channels/dev/5')
})

test('what has not been taken in says so, and offers nothing yet', () => {
  render(<Message {...about({ onReact: () => {}, message: message(-1, 'human', '05T09:00', 'Hello', { waits: true }) })} />)
  expect(screen.getByText('Will be read once shop runs')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

test('the run in which it was written is a click away', () => {
  render(<Message {...about({ message: message(7, 'QA lead', '05T09:00', 'Tested', { run: '/p/shop/runs/4' }) })} />)
  expect(screen.getByRole('link', { name: 'Show the run' }).getAttribute('href')).toBe('/p/shop/runs/4')
})
