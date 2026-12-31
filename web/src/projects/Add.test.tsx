import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { reason, Refused } from '../app/api'
import { Add, Repositories } from './Add'

let fetch: ReturnType<typeof vi.fn>
const answers = (body: object, status = 200) => fetch.mockResolvedValueOnce(new Response(JSON.stringify(body), { status }))
const found = (...branches: string[]) => ({ branches, usual: branches[0] })
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as unknown)
const field = (at = 0) => screen.getAllByRole<HTMLInputElement>('textbox', { name: 'Address' })[at]!
const button = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Add project' })

beforeEach(() => { fetch = vi.fn(); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

test('an address leads to its branches, and then the project is added', async () => {
  const onAdded = vi.fn()
  render(<Add onAdded={onAdded} />)
  expect(button().disabled).toBe(true)
  answers(found('main', 'develop'))
  await userEvent.type(field(), 'git@example.com:bakery{Enter}')
  const branch = await screen.findByRole<HTMLSelectElement>('combobox', { name: 'Branch' })
  expect([...branch.options].map(one => one.value)).toEqual(['main', 'develop'])
  await userEvent.selectOptions(branch, 'develop')
  await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), ' cakes ')
  answers({ project: 'cakes' })
  await userEvent.click(button())
  await waitFor(() => expect(onAdded).toHaveBeenCalledWith('cakes'))
  expect(sent()).toEqual([
    ['/api/branches', { address: 'git@example.com:bakery' }],
    ['/api/add', { repositories: [{ address: 'git@example.com:bakery', branch: 'develop' }], name: 'cakes' }],
  ])
})

describe('once you have left the page', () => {
  let answer: (response: Response) => void
  const onAdded = vi.fn()
  const sends = async () => {
    onAdded.mockClear()
    const { unmount } = render(<Add onAdded={onAdded} />)
    answers(found('main'))
    await userEvent.type(field(), 'git@example.com:bakery{Enter}')
    await screen.findByRole('combobox', { name: 'Branch' })
    fetch.mockReturnValueOnce(new Promise<Response>(resolve => { answer = resolve }))
    await userEvent.click(button())
    return unmount
  }
  const answered = () => act(async () => answer(new Response(JSON.stringify({ project: 'bakery' }))))
  beforeEach(() => history.replaceState(null, '', '/add'))

  test('it does not lead you back', async () => {
    const unmount = await sends()
    unmount()
    await answered()
    expect(onAdded).not.toHaveBeenCalled()
  })

  test('also when the next page is not there yet', async () => {
    await sends()
    history.pushState(null, '', '/activity')
    await answered()
    expect(onAdded).not.toHaveBeenCalled()
  })
})

test('another repository for a project that is there', async () => {
  const onAdded = vi.fn()
  render(<Repositories to="shop" onAdded={onAdded} />)
  expect(screen.queryByRole('textbox', { name: 'Name' })).toBeNull()
  answers(found('main'))
  await userEvent.type(field(), 'git@example.com:oven{Enter}')
  await screen.findByRole('combobox', { name: 'Branch' })
  answers({ project: 'shop' })
  await userEvent.click(screen.getByRole('button', { name: 'Add repository' }))
  await waitFor(() => expect(onAdded).toHaveBeenCalledWith('shop'))
  expect(sent()[1]).toEqual(['/api/add_repository', { project: 'shop', repositories: [{ address: 'git@example.com:oven', branch: 'main' }] }])
})

test('a refusal is a sentence, but an address at its start stays as it is', () => {
  const said = (why: string) => reason(new Refused(why, null, 409))
  expect(said("it's there already")).toBe("It's there already")
  expect(said('git, it seems, is missing')).toBe('Git, it seems, is missing')
  expect(said("https://example.com/shop: it's there already")).toBe("https://example.com/shop: it's there already")
  expect(said('git@example.com:shop: it has no commit')).toBe('git@example.com:shop: it has no commit')
})

test('it looks as soon as you paste an address or leave the field, and only once', async () => {
  render(<Add onAdded={() => {}} />)
  fetch.mockImplementation(async () => new Response(JSON.stringify(found('main'))))
  await userEvent.click(field())
  await userEvent.paste('git@example.com:one')
  await screen.findByRole('combobox')
  await userEvent.tab()
  expect(sent()).toHaveLength(1)
  await userEvent.type(field(), '-more')
  expect(screen.queryByRole('combobox')).toBeNull() // that was about another address
  expect(button().disabled).toBe(true)
  await userEvent.tab()
  await screen.findByRole('combobox')
  expect(sent()[1]).toEqual(['/api/branches', { address: 'git@example.com:one-more' }])
})

test('what is wrong with an address is said there, and Enter tries it again', async () => {
  render(<Add onAdded={() => {}} />)
  answers({ error: 'it has no commit yet. Push one first', field: 'address' }, 409)
  await userEvent.type(field(), 'git@example.com:bakery{Enter}')
  expect((await screen.findByRole('alert')).textContent).toBe('It has no commit yet. Push one first')
  expect(button().disabled).toBe(true)
  answers(found('main'))
  await userEvent.type(field(), '{Enter}')
  await screen.findByRole('combobox')
  expect(screen.queryByRole('alert')).toBeNull()
})

test('an answer for an address that you have changed meanwhile counts for nothing', async () => {
  render(<Add onAdded={() => {}} />)
  let answer!: (response: Response) => void
  fetch.mockReturnValueOnce(new Promise<Response>(resolve => { answer = resolve }))
  await userEvent.type(field(), 'git@example.com:one{Enter}')
  await userEvent.type(field(), '-more')
  await act(async () => answer(new Response(JSON.stringify(found('main')))))
  expect(screen.queryByRole('combobox')).toBeNull()
  expect(button().disabled).toBe(true)
})

test('without a default branch you have to select one', async () => {
  render(<Add onAdded={() => {}} />)
  answers({ branches: ['one', 'two'], usual: null })
  await userEvent.type(field(), 'git@example.com:bakery{Enter}')
  const branch = await screen.findByRole('combobox')
  expect(button().disabled).toBe(true)
  await userEvent.selectOptions(branch, 'two')
  expect(button().disabled).toBe(false)
})

test('several repositories, of which an empty one does not count and one can be removed', async () => {
  render(<Add onAdded={() => {}} />)
  fetch.mockImplementation(async () => new Response(JSON.stringify(found('main'))))
  await userEvent.type(field(), 'git@example.com:one{Enter}')
  for (const at of [1, 2]) {
    await userEvent.click(screen.getByRole('button', { name: 'Another repository' }))
    await userEvent.type(field(at), `git@example.com:more-${at}{Enter}`)
  }
  await waitFor(() => expect(screen.getAllByRole('combobox')).toHaveLength(3))
  await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[1]!)
  await userEvent.click(screen.getByRole('button', { name: 'Another repository' }))
  await userEvent.click(button())
  expect(sent().at(-1)).toEqual(['/api/add', { repositories: ['one', 'more-2'].map(one => ({ address: `git@example.com:${one}`, branch: 'main' })), name: null }])
})

test('what is refused in the end is said where it belongs, and nothing is lost', async () => {
  render(<Add onAdded={() => {}} />)
  answers(found('main'))
  await userEvent.type(field(), 'git@example.com:bakery{Enter}')
  await screen.findByRole('combobox')
  for (const [field, why] of [['name', 'there is a project bakery already'], ['address', "it's there already"], [null, "Git doesn't know your name"]] as const) {
    answers({ error: why, field }, 409)
    await userEvent.click(button())
    expect((await screen.findByRole('alert')).textContent!.toLowerCase()).toBe(why.toLowerCase())
  }
  expect(field().value).toBe('git@example.com:bakery')
  await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), 'x')
  expect(screen.queryByRole('alert')).toBeNull()
})
