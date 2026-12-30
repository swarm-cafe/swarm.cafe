import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { shell } from '../chat/made-up'
import type { SettingName, SettingsFile, SettingsShown } from '../data'
import { archived, backup, channels, checks, general, limits, models, repositories, settings, team } from './made-up'
import { covers, nameOf } from './saves'
import { Settings, SettingsNav } from './Settings'

let fetch: ReturnType<typeof vi.fn>
const answers = (body: object, status = 200) => fetch.mockResolvedValueOnce(new Response(JSON.stringify(body), { status }))
const refuses = (error: string, field: string | null = null, status = 400) => answers({ error, field }, status)
const sent = () => fetch.mock.calls.map(([to, { body }]) => [to, JSON.parse(body as string)] as [string, Record<string, unknown>])
const opened = (shown: SettingsShown, file: Partial<SettingsFile> = {}) => {
  const { rerender } = render(<Settings page={settings(shown, file)} />)
  return (shown: SettingsShown, file: Partial<SettingsFile> = {}) => rerender(<Settings page={settings(shown, file)} />)
}
const click = (role: string, name: string | RegExp) => userEvent.click(screen.getByRole(role, { name }))
const more = () => userEvent.click(screen.getAllByText('More').at(-1)!)
const field = (name: string) => screen.getByRole<HTMLInputElement>('textbox', { name })
const row = (at: string) => document.querySelector<HTMLElement>(`[data-at="${at}"]`)!
const types = async (name: string, text: string) => {
  await userEvent.clear(field(name))
  await userEvent.type(field(name), text)
  await userEvent.tab()
}
const selects = (name: string, option: string) => userEvent.selectOptions(screen.getByRole('combobox', { name }), option)

beforeEach(() => {
  let number = 1
  fetch = vi.fn(async () => new Response(JSON.stringify({ seen: `next ${number++}` })))
  vi.stubGlobal('fetch', fetch)
})
afterEach(() => vi.unstubAllGlobals())

describe('every setting has a field', () => {
  const number = (shown: SettingsShown, label: string) => async () => { opened(shown); await more(); await types(label, '7') }
  const repository = async () => { opened(repositories); await click('button', 'Edit shop') }
  const employee = async () => { opened(team); await click('button', 'Edit coder') }
  const tools = async () => { opened(checks); await click('button', 'Edit the tools') }
  const gate = (path: string[], label: string) => [number(checks, label), path, 7] as const

  /** What you do, and which place of the file gets what. The types want an entry here for each setting that there is. */
  const FIELDS: Record<SettingName, readonly [does: () => Promise<unknown>, path: (string | number)[], value: unknown]> = {
    'limits.coders': [number(limits, 'Coders'), ['limits', 'coders'], 7],
    'limits.coder_minutes': [number(limits, 'On a task'), ['limits', 'coder_minutes'], 7],
    'limits.answer_minutes': [number(limits, 'On an answer or a review'), ['limits', 'answer_minutes'], 7],
    'limits.plan_minutes': [number(limits, 'On a plan'), ['limits', 'plan_minutes'], 7],
    'limits.ci_minutes': [number(limits, 'On an epic, as the CI agent'), ['limits', 'ci_minutes'], 7],
    'limits.thread_messages': [number(limits, 'Messages in a thread'), ['limits', 'thread_messages'], 7],
    'slots.check': [number(limits, 'Checks'), ['slots', 'check'], 7],
    'slots.verify': [number(limits, 'Whole suites'), ['slots', 'verify'], 7],
    'port': [number(limits, 'Port'), ['port'], 7],
    'assistant': [async () => { opened(models); await selects('Assistant', 'Opus · low') }, ['assistant'], { provider: 'claude', model: 'opus low' }],
    'importer': [async () => { opened(models); await selects('Import', 'Opus · low') }, ['importer'], { provider: 'claude', model: 'opus low' }],
    'backup': [async () => { opened(backup); await types('Repository', ' github.com/you/settings ') }, [], null],
    'repositories[].name': [async () => { await repository(); await more(); await types('Name', 'store') }, ['repositories', 0, 'name'], 'store'],
    'repositories[].address': [async () => { await repository(); await types('Address', 'git@example.com:x') }, ['repositories', 0, 'address'], 'git@example.com:x'],
    'repositories[].branch': [async () => { await repository(); await types('Branch', 'next') }, ['repositories', 0, 'branch'], 'next'],
    'repositories[].merge': [async () => { await repository(); await selects('Merging', 'commit') }, ['repositories', 0, 'merge'], 'commit'],
    'repositories[].needs': [async () => { await repository(); await click('button', 'mails') }, ['repositories', 0, 'needs'], ['api', 'mails']],
    'author': [async () => { opened(general); await userEvent.type(field('Name in commits'), 'Olive'); await types('Address in commits', 'o@example.com') }, ['author'], { name: 'Olive', address: 'o@example.com' }],
    'branch_prefix': [async () => { opened(general); await more(); await types('Branches', 'ai/') }, ['branch_prefix'], 'ai/'],
    'protected': [async () => { opened(general); await types('Protected files', 'a/**\n\n b.md ') }, ['protected'], ['a/**', 'b.md']],
    'approval': [async () => { opened(general); await click('switch', 'Your approval') }, ['approval'], 'owner'],
    'where': [async () => { opened(general); await selects('Whole suite', 'project') }, ['where'], 'project'],
    'transitions': [async () => { opened(team); await more(); await selects('Yes or no', 'Opus · low') }, ['transitions'], 'opus low'],
    'default_provider': [async () => { opened({ ...team, offered: [...team.offered, { name: 'other', models: ['one'], efforts: [] }] }); await more(); await selects('Provider', 'Other') }, ['default_provider'], 'other'],
    'providers': [async () => { opened(team); await more(); await selects('Medium of Claude', 'Opus · low') }, ['providers', 'claude', 'difficulties', 'medium'], 'opus low'],
    'employees[].name': [async () => { await employee(); await types('Name', 'Ada') }, ['employees', 2, 'name'], 'Ada'],
    'employees[].role': [async () => { await employee(); await selects('Role', 'dev lead') }, ['employees', 2, 'role'], 'dev_lead'],
    'employees[].difficulty': [async () => { opened(team); await selects('Model of coder', 'Low: Sonnet · medium') }, ['employees', 2], { difficulty: 'low', provider: null, model: null }],
    'employees[].provider': [async () => { opened(team); await selects('Model of coder', 'Fable · low') }, ['employees', 2], { difficulty: null, provider: 'claude', model: 'fable low' }],
    'employees[].model': [async () => { opened(team); await selects('Model of QA lead', 'Opus · low') }, ['employees', 3], { difficulty: null, provider: 'claude', model: 'opus low' }],
    'employees[].personality': [async () => { await employee(); await types('Personality', 'Says "ü".\nOften') }, ['employees', 2, 'personality'], 'Says "ü".\nOften'],
    'channels': [async () => { opened(channels); await click('button', 'Edit product'); await click('button', 'coder') }, ['channels', 'product'], ['product manager', 'coder']],
    'check.silence_minutes': gate(['check', 'silence_minutes'], 'Silence of the check'),
    'verify.silence_minutes': gate(['verify', 'silence_minutes'], 'Silence of the whole suite'),
    'tools.base': [async () => { await tools(); await types('Image', 'debian:trixie') }, ['tools', 'base'], 'debian:trixie'],
    'tools.setup': [async () => { await tools(); await types('Installed on top', 'one\ntwo') }, ['tools', 'setup'], ['one', 'two']],
    'tools.caches': [async () => { await tools(); await userEvent.type(field('Variable or path'), '/nix'); await userEvent.type(field('Folder'), 'nix'); await userEvent.click(within(row('tools.caches./nix')).getByRole('button', { name: 'Add' })) }, ['tools', 'caches', '/nix'], 'nix'],
  }

  test.each(Object.entries(FIELDS))('%s', async (name, [does, path, value]) => {
    await does()
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce())
    const [[to, given]] = sent() as [[string, Record<string, unknown>]]
    if (name === 'backup') return expect([to, given]).toEqual(['/api/backup', { address: 'github.com/you/settings' }])
    const file = ['limits', 'slots', 'port', 'assistant', 'importer'].some(one => covers(one, name)) ? 'shared' : /^(check|verify|tools)\./.test(name) ? 'gates' : 'project'
    expect([to, given]).toEqual(['/api/set', { file, project: file === 'shared' ? null : 'shop', path, value, seen: 'one' }])
  })
})

test('a place is named as the server does it', () => {
  expect(nameOf(['employees', 0, 'name'])).toBe('employees[0].name')
  expect(covers('employees[1]', 'employees[10]')).toBe(false)
  expect(covers('check', 'checks')).toBe(false)
  expect(['a', 'a.b', 'a[0].b'].every(one => covers('a', one))).toBe(true)
})

test('Enter saves once, Escape takes it back, and nothing typed sends nothing', async () => {
  opened(limits)
  await userEvent.type(field('Coders'), '5{Escape}')
  expect(field('Coders').value).toBe('2')
  await userEvent.tab()
  expect(fetch).not.toHaveBeenCalled()
  await userEvent.type(field('Coders'), '{Backspace}5{Enter}')
  await userEvent.tab()
  await act(async () => {})
  expect(sent().map(([, { value }]) => value)).toEqual([5])
  expect(field('Coders').value).toBe('5') // before the page has it
})

test('an emptied field gets its default, and what is no number is sent as it is', async () => {
  const gets = opened(limits)
  await userEvent.clear(field('Port'))
  await userEvent.tab()
  await waitFor(() => expect(sent()[0]![1]).toMatchObject({ path: ['port'], value: null }))
  gets(limits, { seen: 'next 1' }) // the file said the default itself
  expect(field('Port').value).toBe('4747')
  await types('Port', 'many')
  await waitFor(() => expect(sent()[1]![1]).toMatchObject({ value: 'many' }))
})

test('two changes right after each other: the second one knows the file that the first one made', async () => {
  opened(limits)
  await types('Coders', '3')
  await types('Port', '4848')
  await waitFor(() => expect(sent().map(([, { seen }]) => seen)).toEqual(['one', 'next 1']))
})

test('a mistake is said at its field, and stays there until it is corrected', async () => {
  opened(limits)
  refuses("it's 80, but it has to be at least 1024", 'port')
  await types('Port', '80')
  expect((await within(row('port')).findByRole('alert')).textContent).toBe("It's 80, but it has to be at least 1024")
  expect(field('Port').value).toBe('80')
  await userEvent.click(field('Port'))
  await userEvent.tab()
  expect(fetch).toHaveBeenCalledOnce() // the same isn't tried again
  await types('Port', '4848')
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
})

test('a circle is said at the repository where it was found', async () => {
  opened(repositories)
  await click('button', 'Edit api')
  await selects('Needs', 'These')
  refuses('shop needs api, which needs shop. That is a circle', 'repositories[0].needs')
  await click('button', 'shop')
  expect((await within(row('repositories[0]')).findByRole('alert')).textContent).toContain('circle')
  expect(within(row('repositories[1]')).queryByRole('alert')).toBeNull()
})

test('a mistake that is nowhere on the page is said where you changed something', async () => {
  opened(team)
  refuses('there is no such setting', 'colour')
  await selects('Model of coder', 'Low: Sonnet · medium')
  await within(row('employees[2]')).findByRole('alert')
})

test('nobody has said what it needs, or it needs none', async () => {
  opened(repositories)
  await click('button', 'Edit api')
  const needs = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Needs' })
  expect(needs.value).toBe('unknown')
  await selects('Needs', 'No other one')
  await click('button', 'Edit mails')
  const others = screen.getAllByRole<HTMLSelectElement>('combobox', { name: 'Needs' })
  expect(others[1]!.value).toBe('none')
  await userEvent.selectOptions(others[1]!, 'Not said yet')
  await waitFor(() => expect(sent().map(([, { path, value }]) => [path, value])).toEqual([[['repositories', 1, 'needs'], []], [['repositories', 2, 'needs'], null]]))
})

test('somebody else changed the file meanwhile: you see what it says now', async () => {
  const gets = opened(limits)
  refuses('The file was changed meanwhile. This is how it is now', null, 409)
  await types('Coders', '9')
  await within(row('limits.coders')).findByText(/changed meanwhile/)
  gets({ ...limits, coders: 4 }, { seen: 'by hand' })
  expect(field('Coders').value).toBe('4')
  await types('Coders', '9')
  await waitFor(() => expect(sent()[1]![1]).toMatchObject({ value: 9, seen: 'by hand' }))
})

test('what you type stays when something else on the page changes', async () => {
  const gets = opened(limits)
  await userEvent.type(field('Coders'), '5')
  gets({ ...limits, port: 5000 }, { seen: 'by hand' })
  expect([field('Coders').value, field('Port').value]).toEqual(['25', '5000'])
})

test('what is wrong in the file, and what only applies later', () => {
  opened(team, { wrong: [{ at: 'employees[2].difficulty', why: "there is no 'hard'" }, { at: 'where', why: "there is no 'moon'" }], later: ['employees[0].model', 'employees'] })
  expect(within(row('employees[2]')).getByRole('alert').textContent).toBe("There is no 'hard'")
  expect(screen.getByRole('status').textContent).toContain("where: there is no 'moon'")
  within(row('employees[0]')).getByText('Applies from the next start')
  expect(screen.getAllByText('Applies from the next start')).toHaveLength(2) // and at the heading, as somebody is gone
})

test('a file that cannot be read has no fields, and says where it is', () => {
  render(<Settings page={settings(general, { wrong: [{ at: '', why: "the file isn't valid YAML in line 3" }] }, { shown: null })} />)
  expect(screen.getByRole('status').textContent).toMatch(/project\.yaml.*The file isn't valid YAML in line 3/)
  expect(screen.queryByRole('textbox')).toBeNull()
})

test('nothing can be changed in an archived project', () => {
  render(<Settings page={settings(general, {}, { fixed: "The settings of shop can't be changed, since it's archived. Unarchive it first" })} />)
  expect(screen.getByRole('status').textContent).toContain('Unarchive it first')
  expect(field('Protected files').matches(':disabled')).toBe(true)
  expect(screen.getByRole('link', { name: 'Archived projects' }).getAttribute('href')).toBe('/settings/archived')
})

describe('the navigation', () => {
  test('all pages, and the ones of the selected project', () => {
    render(<SettingsNav shell={shell} current="/settings/p/shop/team" />)
    const links = screen.getAllByRole('link').map(one => one.getAttribute('href'))
    expect(links).toEqual(['/p/shop/channels/general', ...['accounts', 'limits', 'models', 'backup', 'archived'].map(one => `/settings/${one}`),
      ...['general', 'team', 'channels', 'repositories', 'checks'].map(one => `/settings/p/shop/${one}`), '/settings/p/blog/general'])
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Team')
  })
  test('an archived project, which is in no menu, and no project at all', () => {
    render(<SettingsNav shell={{ ...shell, project: 'old' }} current={null} />)
    screen.getByRole('heading', { name: /old/ })
    cleanup()
    render(<SettingsNav shell={{ ...shell, project: null, projects: [] }} current={null} />)
    expect(screen.getByRole('link', { name: 'Settings' }).getAttribute('href')).toBe('/help')
  })
})

test('an archived project can be opened to read it, until it is being deleted', () => {
  const then = opened(archived)
  expect(screen.getByRole('link', { name: 'old-shop' }).getAttribute('href')).toBe('/p/old-shop/channels/general')
  then({ ...archived, projects: [{ ...archived.projects[0]!, state: 'deleting' }] })
  expect(screen.queryByRole('link', { name: 'old-shop' })).toBeNull()
})

test('archived projects come back, or go for good once their name is typed', async () => {
  opened(archived)
  await click('button', 'Unarchive')
  await click('button', 'Delete')
  const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Delete for good' })
  await userEvent.type(field('Type old-shop'), 'old-sho{Enter}')
  expect(button.disabled).toBe(true)
  await userEvent.type(field('Type old-shop'), 'p')
  await userEvent.click(button)
  await waitFor(() => expect(sent()).toEqual([['/api/unarchive', { project: 'old-shop' }], ['/api/delete', { project: 'old-shop', typed: 'old-shop' }]]))
})
