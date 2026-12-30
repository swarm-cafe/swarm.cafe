import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { general, settings } from './made-up'
import { Settings } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as [string, Record<string, unknown>])
const opened = (shown = general) => render(<Settings page={settings(shown)} />)
beforeEach(() => { fetch = vi.fn(async () => new Response('{"seen":"two"}')); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

test('only one of the two approvals is on', async () => {
  opened({ ...general, approval: 'owner' })
  const github = screen.getByRole('switch', { name: 'Approval on GitHub' })
  expect([screen.getByRole('switch', { name: 'Your approval' }).ariaChecked ?? 'true', github.getAttribute('aria-checked')]).toEqual(['true', 'false'])
  await userEvent.click(github)
  await userEvent.click(screen.getByRole('switch', { name: 'Your approval' }))
  await waitFor(() => expect(sent().map(([, { value }]) => value)).toEqual(['merge_request', 'none']))
})

test('an approval that is refused says so where you turned it on, and is off again', async () => {
  opened()
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({ error: 'is for a project on GitHub', field: 'approval' }), { status: 400 }))
  const github = screen.getByRole('switch', { name: 'Approval on GitHub' })
  await userEvent.click(github)
  const why = await screen.findByRole('alert')
  expect(why.closest('.row')!.contains(github)).toBe(true)
  expect(github.getAttribute('aria-checked')).toBe('false')
})

test('a name in commits is saved with its address, once you have left both', async () => {
  opened({ ...general, author_name: 'Olive', author_address: 'o@example.com' })
  await userEvent.clear(screen.getByRole('textbox', { name: 'Name in commits' }))
  await userEvent.tab()
  expect(fetch).not.toHaveBeenCalled()
  await userEvent.clear(screen.getByRole('textbox', { name: 'Address in commits' }))
  await userEvent.tab()
  await waitFor(() => expect(sent()[0]![1]).toMatchObject({ path: ['author'], value: null }))
})

test('archiving', async () => {
  const { rerender } = opened()
  await userEvent.click(screen.getByRole('button', { name: 'Archive' }))
  expect(sent()).toEqual([['/api/archive', { project: 'shop' }]])
  rerender(<Settings page={settings({ ...general, archives: true })} />)
  screen.getByRole('link', { name: 'Archived projects' })
  expect(screen.getByRole('button', { name: 'Archive' }).matches(':disabled')).toBe(true)
})

test.each([
  ['it is archived and back again', "The settings of shop can't be changed, since it's archived. Unarchive it first"],
  ['the swarm has refused it', null],
])('once %s, it can be archived again', async (_, fixed) => {
  const { rerender } = opened()
  const button = () => screen.getByRole('button', { name: 'Archive' })
  await userEvent.click(button())
  rerender(<Settings page={settings({ ...general, archives: true })} />)
  expect(button().matches(':disabled')).toBe(true)
  rerender(<Settings page={settings(general, {}, { fixed })} />)
  rerender(<Settings page={settings(general)} />)
  await waitFor(() => expect(button().matches(':disabled')).toBe(false))
  expect(screen.queryByText(/Being archived/)).toBeNull()
})
