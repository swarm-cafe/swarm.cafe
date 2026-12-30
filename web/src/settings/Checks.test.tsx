import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { ChecksShown } from '../data'
import { checks, settings } from './made-up'
import { Settings } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as unknown)
const button = (name: string) => screen.getByRole('button', { name })
const text = () => screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Check' })
beforeEach(() => { fetch = vi.fn(async () => new Response('{"seen":"two"}')); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

const withCheck = (text: string, seen: string): ChecksShown => ({ ...checks, scripts: [{ ...checks.scripts[0]!, text, seen }, checks.scripts[1]!] })

test('a script is saved when you are done, and not when you cancel', async () => {
  render(<Settings page={settings(checks)} />)
  await userEvent.click(button('Edit check'))
  await userEvent.type(text(), 'x')
  await userEvent.click(button('Cancel'))
  await userEvent.click(button('Edit check'))
  expect(text().value).toBe(checks.scripts[0]!.text)
  await userEvent.type(text(), 'just e2e')
  await userEvent.click(button('Done'))
  await waitFor(() => expect(screen.queryByRole('textbox', { name: 'Check' })).toBeNull())
  expect(sent()).toEqual([['/api/script', { project: 'shop', name: 'check', text: `${checks.scripts[0]!.text}just e2e`, seen: 'c1' }]])
})

test('a script that somebody else has changed is not overwritten, and what you wrote is not lost', async () => {
  const { rerender } = render(<Settings page={settings(checks)} />)
  await userEvent.click(button('Edit check'))
  await userEvent.type(text(), 'mine')
  rerender(<Settings page={settings(withCheck('theirs\n', 'c2'))} />)
  expect(text().value).toContain('mine')
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({ error: 'The file was changed meanwhile. This is how it is now' }), { status: 409 }))
  await userEvent.click(button('Done'))
  await screen.findByText(/changed meanwhile/)
  expect(text().value).toBe('theirs\n')
  expect(document.querySelector('pre')!.textContent).toContain('mine')
  await userEvent.type(text(), 'both')
  await userEvent.click(button('Done'))
  await waitFor(() => expect(sent()[1]).toEqual(['/api/script', { project: 'shop', name: 'check', text: 'theirs\nboth', seen: 'c2' }]))
})

test('an adopted repository has its own checks, so there is nothing to edit but the requirements', () => {
  render(<Settings page={settings({ ...checks, scripts: [], adopted: ['shop', 'api'] })} />)
  screen.getByText('shop and api have their own checks, in the repository.')
  expect(screen.getAllByRole('button').map(one => one.ariaLabel ?? one.getAttribute('aria-label'))).toEqual(['Edit requirements'])
})
