import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { line } from '../board/made-up'
import type { RepositorySet } from '../data'
import { channels, repositories, repository, settings } from './made-up'
import { Settings } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as [string, Record<string, unknown>])
beforeEach(() => { fetch = vi.fn(async () => new Response('{"seen":"two"}')); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

test('only an imported one can be adopted, and one that is being adopted leads to its epic', async () => {
  render(<Settings page={settings(repositories)} />)
  expect(screen.getByRole('link', { name: /#71/ }).getAttribute('href')).toBe('/p/shop/tickets/71')
  const adopt = screen.getByRole<HTMLButtonElement>('button', { name: 'Adopt' }) // only api's
  await userEvent.click(adopt)
  await waitFor(() => expect(sent()).toEqual([['/api/adopt', { project: 'shop', repository: 'api' }]]))
})

test('one can be adopted again after its epic was cancelled', async () => {
  const only = (its: Partial<RepositorySet>) => <Settings page={settings({ ...repositories, repositories: [repository('api', { adopted: false, ...its })] })} />
  const { rerender } = render(only({}))
  await userEvent.click(screen.getByRole('button', { name: 'Adopt' }))
  rerender(only({ waits: true }))
  screen.getByText(/Being adopted…/)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Adopt' }).disabled).toBe(true)
  rerender(only({ adopting: line(72, 'epic', 'Adopt api', 'in_progress') }))
  expect(screen.queryByRole('button', { name: 'Adopt' })).toBeNull()
  rerender(only({}))
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Adopt' }).disabled).toBe(false)
  expect(screen.queryByText(/Being adopted…/)).toBeNull()
})

test('one can be adopted again after the swarm has refused it', async () => {
  const only = (its: Partial<RepositorySet>) => <Settings page={settings({ ...repositories, repositories: [repository('api', { adopted: false, ...its })] })} />
  const { rerender } = render(only({}))
  const adopt = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Adopt' })
  let answers!: (response: Response) => void
  fetch.mockReturnValueOnce(new Promise<Response>(resolve => { answers = resolve }))
  await userEvent.click(adopt())
  expect(adopt().disabled).toBe(true) // until it's answered, so a second click asks for nothing
  rerender(only({ waits: true }))
  rerender(only({}))
  await act(async () => answers(new Response('{}'))) // after the page has shown all of it
  await waitFor(() => expect(adopt().disabled).toBe(false))
  expect(screen.queryByText(/Being adopted…/)).toBeNull()
})

test('another one is added as with a project, unless others are on their way', async () => {
  const { rerender } = render(<Settings page={settings(repositories)} />)
  await userEvent.click(screen.getByRole('button', { name: 'Add repository' }))
  screen.getByRole('textbox', { name: 'Address' })
  rerender(<Settings page={settings({ ...repositories, adds: true })} />)
  expect(screen.queryByRole('textbox', { name: 'Address' })).toBeNull()
  expect(screen.getByRole('link', { name: 'See the import' }).getAttribute('href')).toBe('/p/shop/import')
})

test('a channel is added and removed, but not twice', async () => {
  render(<Settings page={settings(channels)} />)
  await userEvent.click(screen.getByRole('button', { name: 'Add channel' }))
  const name = screen.getByRole('textbox', { name: 'Name of the new channel' })
  await userEvent.type(name, '#dev{Enter}')
  expect(screen.getByRole('alert').textContent).toBe('There is a channel dev already')
  await userEvent.type(name, 'ops{Enter}')
  await userEvent.click(screen.getByRole('button', { name: 'Edit product' }))
  await userEvent.click(within(document.querySelector<HTMLElement>('[data-at="channels.product"]')!).getByRole('button', { name: 'Remove' }))
  await waitFor(() => expect(sent().map(([, { path, value }]) => [path, value])).toEqual([[['channels', 'devops'], []], [['channels', 'product'], null]]))
})
