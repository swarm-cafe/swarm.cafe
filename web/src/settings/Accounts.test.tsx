import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { AccountsShown } from '../data'
import { account, accounts, settings, signIn } from './made-up'
import { Settings } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as unknown)
const opened = (more: Partial<AccountsShown> = {}) => render(<Settings page={settings({ ...accounts, ...more })} />)
const click = (name: string) => userEvent.click(screen.getByRole('button', { name }))
beforeEach(() => { fetch = vi.fn(async () => new Response('{}')); vi.stubGlobal('fetch', fetch) })
afterEach(() => vi.unstubAllGlobals())

test('a provider is connected, managed and disconnected', async () => {
  const { rerender } = opened({ providers: [account('claude', { state: 'none' })] })
  await click('Connect')
  expect(sent()).toEqual([['/api/sign_in', { name: 'claude', way: 'claude', repository: null }]])
  rerender(<Settings page={settings(accounts)} />)
  screen.getByText('Connected · used by 10 employees')
  await click('Manage Claude')
  await click('Sign in again')
  await click('Disconnect')
  await waitFor(() => expect(sent().at(-1)).toEqual(['/api/sign_out', { name: 'claude' }]))
})

test('a code is sent once, and is gone from the page', async () => {
  opened({ providers: [account('claude', { signing_in: signIn({ step: 'agrees', link: 'https://claude.ai/oauth/x', takes_code: true }) })] })
  const link = screen.getByRole('link', { name: 'Open the page of Claude' })
  expect([link.getAttribute('href'), link.getAttribute('target')]).toEqual(['https://claude.ai/oauth/x', '_blank'])
  const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Code' })
  await userEvent.type(field, 'a#b{Enter}')
  await waitFor(() => expect(field.value).toBe(''))
  expect(sent()).toEqual([['/api/sign_in_code', { name: 'claude', code: 'a#b' }]])
})

test('a code that is refused stays, and it says why', async () => {
  opened({ providers: [account('claude', { signing_in: signIn({ step: 'agrees', takes_code: true }) })] })
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({ error: "that isn't a code", field: 'code' }), { status: 400 }))
  await userEvent.type(screen.getByRole('textbox', { name: 'Code' }), 'a b')
  await click('Send')
  expect((await screen.findByRole('alert')).textContent).toBe("That isn't a code")
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Code' }).value).toBe('a b')
})

test('a command in what the swarm says is shown as code', () => {
  const its = { way: 'account', step: 'failed', wrong: '`gh` ended without a sign-in' } as const
  opened({ wrong: 'Run `swarmcafe login claude` again', github_wrong: 'Make a new one with `swarmcafe login github`', signing_in: signIn(its) })
  const alerts = screen.getAllByRole('alert')
  expect(alerts.map(one => [one.textContent, one.querySelector('code')?.textContent])).toEqual([
    ['Run swarmcafe login claude again', 'swarmcafe login claude'], ['gh ended without a sign-in', 'gh'],
    ['Make a new one with swarmcafe login github', 'swarmcafe login github']])
})

test('GitHub offers both ways', async () => {
  opened({ github: [] })
  const code = screen.getByRole('region', { name: 'Code' })
  await userEvent.click(within(code).getByRole('button', { name: 'Connect' }))
  const field = screen.getByRole<HTMLInputElement>('textbox', { name: 'Repository' })
  expect(field.value).toBe('acme/shop')
  fetch.mockResolvedValueOnce(new Response(JSON.stringify({ error: "that isn't a repository on GitHub", field: 'repository' }), { status: 400 }))
  await click('Make an app')
  expect((await screen.findByRole('alert')).closest('.row')!.contains(field)).toBe(true)
  await click('Use your account')
  expect(sent()).toEqual([
    ['/api/sign_in', { name: 'github', way: 'app', repository: 'acme/shop' }], ['/api/sign_in', { name: 'github', way: 'account', repository: null }],
  ])
})

test('the form for the app goes to GitHub, in another tab', () => {
  const action = 'https://github.com/settings/apps/new?state=s'
  const { container } = opened({ signing_in: signIn({ way: 'app', step: 'makes', repository: 'acme/shop', form: { action, manifest: '{"name":"x"}' } }) })
  const form = container.querySelector('form')!
  expect([form.getAttribute('action'), form.method, form.target]).toEqual([action, 'post', '_blank'])
  expect(new FormData(form).get('manifest')).toBe('{"name":"x"}')
})

test('what failed is tried again in the same way, or left', async () => {
  opened({ signing_in: signIn({ way: 'app', step: 'failed', repository: 'acme/shop', wrong: 'it took too long' }) })
  await click('Try again')
  await click('Close')
  await waitFor(() => expect(sent()).toEqual([
    ['/api/sign_in', { name: 'github', way: 'app', repository: 'acme/shop' }], ['/api/cancel_sign_in', { name: 'github' }],
  ]))
})
