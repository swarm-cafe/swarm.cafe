import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Hit, Hits } from '../data'
import { Search } from './Search'

const hit = (title: string, opens: string, more: Partial<Hit> = {}): Hit =>
  ({ project: 'shop', kind: 'message', at: '2026-01-05T09:00:00Z', title, who: 'coder', text: 'The words', opens, ...more })
const two: Hits = { left_out: [], found: [hit('#dev', '/p/shop/channels/dev/7?message=9'), hit('#18 Gift cards', '/p/shop/tickets/18', { kind: 'ticket', who: null })] }
let fetch: ReturnType<typeof vi.fn>
const answers = (hits: Hits) => fetch.mockImplementation(async () => new Response(JSON.stringify(hits)))
const asked = () => fetch.mock.calls.map(([to]) => Object.fromEntries(new URL(to as string, 'http://localhost').searchParams))
const field = () => screen.getByRole('combobox', { name: 'Search' })

beforeEach(() => {
  history.replaceState(null, '', '/activity')
  fetch = vi.fn()
  answers(two)
  vi.stubGlobal('fetch', fetch)
})
afterEach(() => { vi.unstubAllGlobals() })

test('Ctrl+K leads to the field', () => {
  render(<Search project="shop" several />)
  expect(document.activeElement).not.toBe(field())
  const key = new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true })
  act(() => { document.dispatchEvent(key) })
  expect(document.activeElement).toBe(field())
  expect(key.defaultPrevented).toBe(true)
})

test('it looks in the project, or in all', async () => {
  render(<Search project="shop" several />)
  await userEvent.type(field(), 'gift "card')
  await screen.findAllByRole('option')
  expect(asked().at(-1)).toEqual({ words: 'gift "card', project: 'shop' })
  await userEvent.click(screen.getByRole('button', { name: 'All projects' }))
  await waitFor(() => expect(asked().at(-1)).toEqual({ words: 'gift "card' }))
})

test('the arrows choose a result, and Enter opens it where it was written', async () => {
  render(<Search project="shop" several={false} />)
  expect(screen.queryByRole('button', { name: 'All projects' })).toBeNull()
  await userEvent.type(field(), 'gift')
  await screen.findAllByRole('option')
  expect(screen.getByRole('option', { selected: true }).textContent).toMatch(/#dev/)
  await userEvent.keyboard('{ArrowDown}')
  expect(screen.getByRole('option', { selected: true }).textContent).toMatch(/Gift cards/)
  await userEvent.keyboard('{ArrowDown}{ArrowUp}{Enter}')
  expect(location.pathname + location.search).toBe('/p/shop/channels/dev/7?message=9')
  expect(screen.queryByRole('option')).toBeNull()
})

test('an arrow before there are results does not lose the first one', async () => {
  render(<Search project="shop" several={false} />)
  fireEvent.focus(field())
  fireEvent.change(field(), { target: { value: 'gift' } })
  fireEvent.keyDown(field(), { key: 'ArrowDown' })
  await screen.findAllByRole('option')
  expect(screen.getByRole('option', { selected: true }).textContent).toMatch(/#dev/)
})

test('it says when nothing was found, what could not be searched, and why it failed', async () => {
  answers({ found: [], left_out: ['blog'] })
  render(<Search project="shop" several />)
  await userEvent.type(field(), 'x')
  await screen.findByText('Nothing has all of these words.')
  expect(screen.getByText('Can\'t be searched now: blog')).toBeTruthy()
  fetch.mockImplementation(async () => new Response('{"error":"the database can\'t be read","field":null}', { status: 409 }))
  await userEvent.type(field(), 'y')
  expect((await screen.findByRole('alert')).textContent).toBe('The database can\'t be read.')
})

test('the answer to earlier words does not come over a later one', async () => {
  let late: (response: Response) => void = () => {}
  fetch.mockImplementationOnce(() => new Promise<Response>(resolve => { late = resolve }))
  render(<Search project="shop" several />)
  fireEvent.focus(field())
  fireEvent.change(field(), { target: { value: 'first' } })
  await waitFor(() => expect(asked()).toHaveLength(1))
  answers({ found: [hit('#later', '/p/shop/channels/later/1?message=1')], left_out: [] })
  fireEvent.change(field(), { target: { value: 'second' } })
  await screen.findByText(/#later/)
  await act(async () => { late(new Response(JSON.stringify(two))) })
  expect(screen.getAllByRole('option')).toHaveLength(1)
})

test('Enter opens nothing that was found for earlier words or in another scope', async () => {
  render(<Search project="shop" several />)
  await userEvent.type(field(), 'gift')
  await screen.findAllByRole('option')
  let late: (response: Response) => void = () => {}
  const waits = () => fetch.mockImplementationOnce(() => new Promise<Response>(resolve => { late = resolve }))
  const opensNothing = async () => {
    expect(screen.getAllByRole('option')).toHaveLength(2) // the last answer stays
    await userEvent.type(field(), '{Enter}')
    expect(location.pathname).toBe('/activity')
  }
  waits()
  await userEvent.type(field(), 's')
  await opensNothing()
  await waitFor(() => expect(asked()).toHaveLength(2))
  await act(async () => { late(new Response(JSON.stringify(two))) })
  waits()
  await userEvent.click(screen.getByRole('button', { name: 'All projects' }))
  await opensNothing()
  await waitFor(() => expect(asked()).toHaveLength(3))
  await act(async () => { late(new Response(JSON.stringify(two))) })
  await userEvent.type(field(), ' {Enter}') // a space at the end changes nothing
  expect(location.pathname).toBe('/p/shop/channels/dev/7')
})

test('Escape closes it', async () => {
  render(<Search project={null} several={false} />)
  expect(field().getAttribute('placeholder')).toBe('Search #help')
  await userEvent.type(field(), 'gift')
  await screen.findAllByRole('option')
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('option')).toBeNull()
})
