import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { settings, team } from './made-up'
import { called, choices } from './models'
import { Settings } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([, { body }]) => { const { path, value } = JSON.parse(body as string); return [path, value] as unknown })
beforeEach(() => { fetch = vi.fn(async () => new Response('{"seen":"two"}')); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

test('somebody new has the model of the others in the role', async () => {
  render(<Settings page={settings(team)} />)
  await userEvent.click(screen.getByRole('button', { name: 'Add employee' }))
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Role of the new employee' }), 'QA lead')
  await userEvent.type(screen.getByRole('textbox', { name: 'Name of the new employee' }), ' Ada {Enter}')
  await waitFor(() => expect(screen.queryByText('New employee')).toBeNull())
  expect(sent()).toEqual([[['employees', 5], { name: 'Ada', role: 'qa_lead', difficulty: null, provider: 'claude', model: 'opus high' }]])
})

test('the next one can be added once the page shows the one before', async () => {
  const { rerender } = render(<Settings page={settings(team)} />)
  const button = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Add employee' })
  const adds = async (name: string) => {
    await userEvent.click(button())
    await userEvent.type(screen.getByRole('textbox', { name: 'Name of the new employee' }), `${name}{Enter}`)
    await waitFor(() => expect(screen.queryByText('New employee')).toBeNull())
  }
  await adds('Ada')
  expect(button().disabled).toBe(true)
  rerender(<Settings page={settings({ ...team, employees: [...team.employees, { ...team.employees[2]!, name: 'Ada' }] }, { seen: 'two' })} />)
  fetch.mockResolvedValueOnce(new Response('{"seen":"three"}'))
  await adds('Grace')
  expect(sent()).toMatchObject([[['employees', 5], { name: 'Ada' }], [['employees', 6], { name: 'Grace' }]])
})

test('removing somebody, and a difficulty', async () => {
  render(<Settings page={settings(team)} />)
  await userEvent.click(screen.getByRole('button', { name: 'Edit coder' }))
  await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
  await userEvent.click(screen.getByText('More'))
  await userEvent.click(screen.getByRole('button', { name: 'Remove low' }))
  await userEvent.type(screen.getByRole('textbox', { name: 'Another difficulty of Claude' }), 'top{Enter}')
  const way = ['providers', 'claude', 'difficulties']
  await waitFor(() => expect(sent()).toEqual([[['employees', 2], null], [[...way, 'low'], null], [[...way, 'top'], 'fable low']]))
})

test('two quick clicks on "Remove" remove one, and nobody else can be changed until the page shows who is left', async () => {
  let answers = () => {}
  fetch.mockImplementationOnce(() => new Promise(done => { answers = () => done(new Response('{"seen":"two"}')) }))
  const { rerender } = render(<Settings page={settings(team)} />)
  const model = (name: string) => screen.getByRole('combobox', { name: `Model of ${name}` })
  await userEvent.click(screen.getByRole('button', { name: 'Edit coder' }))
  const remove = screen.getByRole('button', { name: 'Remove' })
  await userEvent.dblClick(remove)
  expect([remove, model('QA lead')].map(one => one.matches(':disabled'))).toEqual([true, true])
  await act(async () => answers())
  expect(model('QA lead').matches(':disabled')).toBe(true) // it's saved, but the numbers here are still the old ones
  const left = { ...team, employees: team.employees.filter(({ name }) => name !== 'coder') }
  rerender(<Settings page={settings(left, { seen: 'two' })} />)
  await userEvent.selectOptions(model('QA lead'), 'Opus · low')
  await waitFor(() => expect(sent()).toEqual([[['employees', 2], null], [['employees', 2], { difficulty: null, provider: 'claude', model: 'opus low' }]]))
})

test('when a removal is refused, the others can be changed again', async () => {
  fetch.mockResolvedValueOnce(new Response('{"error":"Then there would be no coder any more","field":"employees[2]"}', { status: 400 }))
  render(<Settings page={settings(team)} />)
  await userEvent.click(screen.getByRole('button', { name: 'Edit coder' }))
  await userEvent.click(screen.getByRole('button', { name: 'Remove' }))
  await screen.findByText(/no coder any more/)
  expect(screen.getByRole('button', { name: 'Remove' }).matches(':disabled')).toBe(false)
})

test('a provider without difficulties gets the names of the others', async () => {
  render(<Settings page={settings({ ...team, offered: [...team.offered, { name: 'other', models: ['one'], efforts: [] }] })} />)
  await userEvent.click(screen.getByText('More'))
  await userEvent.click(screen.getByRole('button', { name: 'Set them' }))
  await waitFor(() => expect(sent()).toEqual([[['providers', 'other'], { difficulties: { high: 'one', medium: 'one', low: 'one' } }]]))
})

test('what is set is among the choices, also when nobody offers it', () => {
  expect([called('opus high'), called('one'), called('high')]).toEqual(['Opus · high', 'One', 'High'])
  const [first] = choices(team.offered, { difficulty: null, provider: 'claude', model: 'old high' })
  expect(first).toMatchObject({ label: 'Old · high' })
  expect(choices(team.offered, { difficulty: null, provider: 'claude', model: 'opus low' })).toHaveLength(9)
})
