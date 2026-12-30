import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { activity, question, tag } from '../activity/made-up'
import { board, epic, task, waits } from '../board/made-up'
import { channel, line, message, shell, thread } from '../chat/made-up'
import type { ActivityPage, BoardPage, Page, Sent, Shell } from '../data'
import { asks, importing } from '../projects/made-up'
import { building, coder, tool } from '../runs/made-up'
import { limits, settings, team } from '../settings/made-up'
import { ofGiftCards, workflow } from '../workflow/made-up'
import { App } from './App'
import { go } from './browser'
import { Connection } from './connection'

const sent = (page: Partial<Extract<Page, { page: 'channel' }>> = {}, around: Partial<Shell> = {}): Sent =>
  ({ shell: { ...shell, ...around }, page: { ...channel, ...page } })
const gets = (what: Sent) => act(() => Connection.last.gets(what))
let fetch: ReturnType<typeof vi.fn>

const opened = (at: string) => {
  history.replaceState(null, '', at)
  return render(<App />)
}
const seen = () => fetch.mock.calls.filter(([to]) => to === '/api/seen').map(([, { body }]) => JSON.parse(body as string) as { place: unknown, until: number, project: string | null })

beforeEach(() => {
  localStorage.clear()
  Connection.all = []
  Connection.sends = null
  vi.stubGlobal('EventSource', Connection)
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  fetch = vi.fn(async () => new Response('{}'))
  vi.stubGlobal('fetch', fetch)
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

test('the settings have their own navigation, and no link to themselves', async () => {
  const note = { note: "shop doesn't run.", note_leads_to: 'settings' } as const
  opened('/settings/p/shop/team')
  gets({ shell: { ...shell, ...note }, page: settings(team) })
  expect(document.title).toBe('Team · Settings · shop')
  screen.getByText("shop doesn't run.")
  expect(screen.queryByRole('link', { name: 'Open the settings' })).toBeNull()
  expect(screen.queryByRole('link', { name: 'Board' })).toBeNull()
  await userEvent.click(screen.getByRole('link', { name: 'Limits' }))
  expect(Connection.last.url.searchParams.get('page')).toBe('/settings/limits')
  gets({ shell, page: settings(limits) })
  expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Limits')
  await userEvent.click(screen.getByRole('link', { name: 'Settings' }))
  expect(location.pathname).toBe('/p/shop/channels/general')
})

test('the first address leads to the project you looked at last, in #general', () => {
  localStorage.setItem('project', 'blog')
  opened('/')
  expect(Connection.last.url.searchParams.get('project')).toBe('blog')
  const before = history.length
  gets(sent({}, { project: 'blog' }))
  expect(location.pathname).toBe('/p/blog/channels/general')
  expect(history.length).toBe(before) // so that going back doesn't come here again
  expect(Connection.last.page).toBe('/p/blog/channels/general')
})

test('without a project it leads to #help, and there is a button to add one', () => {
  opened('/')
  const around = { project: null, projects: [], channels: [], employees: [] }
  gets(sent({}, around))
  expect(location.pathname).toBe('/help')
  gets(sent({ project: null, channel: 'help', threads: [] }, around))
  const nav = screen.getByRole('navigation')
  expect([...nav.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])).toEqual(
    [['Activity4', '/activity'], ['#help', '/help'], ['Add project', '/add']])
})

test('it remembers the project', () => {
  opened('/p/shop/channels/product')
  gets(sent())
  expect(localStorage.getItem('project')).toBe('shop')
})

test('a link changes the page without loading the website again, and back works', async () => {
  opened('/p/shop/channels/product')
  gets(sent())
  await userEvent.click(within(screen.getByRole('navigation')).getByRole('link', { name: /^# ?dev/ }))
  expect(location.pathname).toBe('/p/shop/channels/dev')
  expect(Connection.last.page).toBe('/p/shop/channels/dev')
  expect(screen.getByText('Yes, all three languages.')).toBeTruthy() // until the new one is there
  act(() => history.back())
  await waitFor(() => expect(Connection.last.page).toBe('/p/shop/channels/product'))
})

test('a thread opens beside its channel and closes again', async () => {
  opened('/p/shop/channels/product')
  gets(sent())
  await userEvent.click(screen.getByRole('link', { name: /3 replies/ }))
  expect(Connection.last.page).toBe('/p/shop/channels/product/1')
  gets(sent({ thread }))
  const pane = screen.getByRole('complementary', { name: 'Thread' })
  expect(within(pane).getByText('Three years.')).toBeTruthy()
  await userEvent.click(within(pane).getByRole('button', { name: 'Close' }))
  expect(location.pathname).toBe('/p/shop/channels/product')
})

test('opening a channel and a thread marks each as read, once', () => {
  opened('/p/shop/channels/product')
  gets(sent({ unread_to: 9 }))
  gets(sent({ unread_to: 9 }))
  expect(seen()).toMatchObject([{ project: 'shop', place: { channel: 'product', thread: null, ticket: null }, until: 9 }])
  act(() => go('/p/shop/channels/product/1'))
  gets(sent({ thread: { ...thread, unread_from: 3, unread_to: 4 } }))
  expect(seen().slice(1)).toMatchObject([{ place: { channel: 'product', thread: 1 }, until: 4 }])
  gets(sent({ unread_to: 12, thread }))
  expect(seen().slice(2)).toMatchObject([{ place: { thread: null }, until: 12 }])
})

test('a tab that you do not look at marks nothing', () => {
  opened('/p/shop/channels/product')
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
  gets(sent({ unread_to: 9 }))
  expect(seen()).toEqual([])
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
  act(() => { document.dispatchEvent(new Event('visibilitychange')) })
  expect(seen()).toHaveLength(1)
})

test('what could not be sent is sent again with the next connection', async () => {
  fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'))
  opened('/p/shop/channels/product')
  gets(sent({ unread_to: 9 }))
  await act(async () => { Connection.last.breaks() })
  gets(sent({ unread_to: 9 }))
  expect(seen()).toHaveLength(2)
})

test('what a swarm that is still starting refused is sent again, and what is wrong with it is not', async () => {
  vi.useFakeTimers()
  try {
    const refuses = (status: number) => fetch.mockResolvedValueOnce(new Response('{"error":"no","field":null}', { status }))
    refuses(409)
    refuses(409)
    refuses(400)
    opened('/p/shop/channels/product')
    gets(sent({ unread_to: 9 }))
    await act(() => vi.advanceTimersByTimeAsync(100))
    expect(seen()).toHaveLength(1)
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(seen()).toHaveLength(3)
    expect(seen().map(({ until }) => until)).toEqual([9, 9, 9])
  } finally {
    vi.useRealTimers()
  }
})

test('nothing is sent again for a page that you have left', async () => {
  vi.useFakeTimers()
  try {
    fetch.mockImplementation(async () => new Response('{"error":"no","field":null}', { status: 409 }))
    const { unmount } = opened('/p/shop/channels/product')
    gets(sent({ unread_to: 9 }))
    unmount() // before the answer has come
    await vi.advanceTimersByTimeAsync(60_000)
    expect(seen()).toHaveLength(1)
  } finally {
    vi.useRealTimers()
  }
})

test('a lost connection keeps the content and says that it can be old', () => {
  opened('/p/shop/channels/product')
  gets(sent())
  expect(screen.queryByRole('status')).toBeNull()
  act(() => Connection.last.breaks())
  expect(screen.getByRole('status').textContent).toMatch(/connection to the swarm is lost/)
  expect(screen.getByText('Yes, all three languages.')).toBeTruthy()
})

test('it says when nobody answers from the beginning', () => {
  opened('/p/shop/channels/product')
  act(() => Connection.last.breaks())
  expect(screen.getByRole('status')).toBeTruthy()
})

test('older threads are asked for with the address, and only in this channel', async () => {
  opened('/p/shop/channels/product')
  gets(sent({ more: true }))
  await userEvent.click(screen.getByRole('button', { name: 'Show older messages' }))
  expect(Connection.last.page).toBe('/p/shop/channels/product?before=1')
  expect(location.search).toBe('')
  act(() => go('/p/shop/channels/dev'))
  expect(Connection.last.page).toBe('/p/shop/channels/dev')
})

test('a project that does not run says why, and an address of nothing says so', () => {
  opened('/p/shop/nowhere')
  expect(Connection.last.page).toBe('/p/shop/nowhere')
  gets({ shell: { ...shell, note: 'shop doesn\'t run. Its settings are wrong' }, page: { page: 'missing', why: 'There is nothing at /p/shop/nowhere', leads_to: null } })
  expect(screen.getByText('shop doesn\'t run. Its settings are wrong')).toBeTruthy()
  expect(screen.getByText('There is nothing at /p/shop/nowhere')).toBeTruthy()
})

test.each([
  ['import', 'See the import', '/p/QA%20lead/import'],
  ['settings', 'Open the settings', '/settings/p/QA%20lead/general'],
] as const)('what a project needs is one click away: %s', (where, name, to) => {
  opened('/p/QA%20lead/channels/general')
  const around = { ...shell, project: 'QA lead' }
  gets({ shell: { ...around, note: 'It does not run', note_leads_to: where }, page: channel })
  expect(within(screen.getByText('It does not run')).getByRole('link', { name }).getAttribute('href')).toBe(to)
  gets({ shell: around, page: { page: 'missing', why: 'Its database cannot be read', leads_to: where } })
  expect(within(screen.getByText('Its database cannot be read')).getByRole('link', { name }).getAttribute('href')).toBe(to)
})

test('a project in its first import only has the line that says so', () => {
  opened('/p/shop/board/epics')
  gets({ shell: { ...shell, note: 'shop is being imported.', note_leads_to: 'import' }, page: { page: 'missing', why: null, leads_to: null } })
  const line = screen.getByText('shop is being imported.')
  within(line).getByRole('link', { name: 'See the import' })
  expect(line.parentElement!.children.length).toBe(1)
})

test('the employees of a project have different colours, the same one in the sidebar and in the chat', () => {
  opened('/p/shop/channels/product')
  gets(sent())
  const colours = (within: string, small: string) => new Set([...document.querySelectorAll(`${within} .avatar`)]
    .filter(one => one.textContent === small).map(one => /colour-\d/.exec(one.className)![0]))
  const team = ['PM', 'DL', 'C', 'QA', 'CI'].map(small => [...colours('nav', small)])
  expect(new Set(team.flat()).size).toBe(5)
  expect([...colours('main', 'PM')]).toEqual(team[0])
})

test('the title of the tab names the page, and the swarm when it is not the usual one', () => {
  opened('/p/shop/channels/product')
  gets(sent())
  expect(document.title).toBe('#product · shop')
  gets(sent({}, { swarm: 'second' }))
  expect(document.title).toBe('#product · shop · second')
})

test('names with a space, an umlaut or a # work as a page, a tag and a link', async () => {
  const employees = ['QA lead', 'Jürgen'].map(name => ({ name, tag: name.toLowerCase().replace(' ', '-'), working: false }))
  opened('/p/a%23b/channels/%C3%BCber%20uns')
  expect(Connection.last.page).toBe('/p/a%23b/channels/%C3%BCber%20uns')
  gets(sent({ project: 'a#b', channel: 'über uns', threads: [line(message(1, 'Jürgen', '05T09:00', '@qa-lead and @Jürgen'))] },
    { project: 'a#b', projects: [{ name: 'a#b', employees: 1, new: 0, note: null }], channels: [{ name: 'über uns', unread: 0 }], employees }))
  expect(within(screen.getByRole('navigation')).getByRole('link', { current: 'page' }).textContent).toBe('#über uns')
  expect(screen.getByText('@qa-lead').getAttribute('href')).toBe('/p/a%23b/employees/QA%20lead')
  await userEvent.click(screen.getByText('@Jürgen'))
  expect(Connection.last.page).toBe('/p/a%23b/employees/J%C3%BCrgen')
})

const posted = (what: string) => fetch.mock.calls.filter(([to]) => to === `/api/${what}`).map(([, { body }]) => JSON.parse(body as string) as Record<string, unknown>)
const narrow = (is: boolean) => {
  const changed: (() => void)[] = []
  const width = { matches: is, addEventListener: (_: string, one: () => void) => changed.push(one), removeEventListener() {} }
  vi.stubGlobal('matchMedia', () => width)
  return (is: boolean) => act(() => { width.matches = is; changed.forEach(one => one()) })
}

test('a channel that its thread covers is not marked as read until you see it', () => {
  const becomes = narrow(true)
  opened('/p/shop/channels/product/1')
  gets(sent({ unread_to: 9, thread: { ...thread, unread_from: 3, unread_to: 4 } }))
  expect(seen()).toMatchObject([{ place: { thread: 1 }, until: 4 }])
  becomes(false)
  expect(seen().slice(1)).toMatchObject([{ place: { thread: null }, until: 9 }])
})

test('there is a box for the channel and one for its thread, and none where nobody reads it', () => {
  opened('/p/shop/channels/product/1')
  gets(sent({ thread }))
  expect(screen.getByRole('textbox', { name: 'Message #product' })).toBeTruthy()
  expect(screen.getByRole('textbox', { name: 'Reply' })).toBeTruthy()
  gets(sent({ thread, can_write: false, note: 'You can only read here.' }))
  expect(screen.queryAllByRole('textbox')).toEqual([])
  expect(screen.getAllByText('You can only read here.')).toHaveLength(2)
  expect(screen.queryAllByRole('button', { name: /React|Correct/ })).toEqual([])
})

test('a reaction is saved, or you are told why not', async () => {
  opened('/p/shop/channels/product')
  gets(sent())
  const its = within(document.querySelector<HTMLElement>('[data-message="5"]')!)
  await userEvent.click(its.getByRole('button', { name: 'React with 👀' }))
  expect(posted('react')).toMatchObject([{ project: 'shop', message: 5, emoji: '👀' }])
  fetch.mockResolvedValueOnce(new Response('{"error":"the swarm is stopping","field":null}', { status: 409 }))
  await userEvent.click(its.getByRole('button', { name: 'React with 👀' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Your reaction 👀 couldn\'t be saved. The swarm is stopping')
  act(() => go('/p/shop/channels/dev'))
  gets(sent({ channel: 'dev' }))
  expect(screen.queryByRole('alert')).toBeNull()
})

test('the first message of a thread is corrected in its thread', async () => {
  opened('/p/shop/channels/product')
  gets(sent())
  await userEvent.click(within(document.querySelector<HTMLElement>('[data-message="1"]')!).getByRole('button', { name: 'Correct' }))
  expect(location.pathname).toBe('/p/shop/channels/product/1')
  gets(sent({ thread }))
  const box = screen.getByRole('textbox', { name: 'Reply' })
  await waitFor(() => expect(box.textContent).toMatch(/gift cards/))
  await userEvent.click(within(box.closest<HTMLElement>('.box')!).getByRole('button', { name: 'Send' }))
  expect(posted('post')).toMatchObject([{ project: 'shop', place: { channel: 'product', thread: 1, ticket: null }, replaces: 1 }])
  await waitFor(() => expect(screen.getByRole('textbox', { name: 'Reply' }).textContent).toBe(''))
})

describe('a correction whose answer comes late', () => {
  let answers: (response: Response) => void
  const correct = (message: number) =>
    userEvent.click(within(screen.getByRole('complementary', { name: 'Thread' }).querySelector<HTMLElement>(`[data-message="${message}"]`)!).getByRole('button', { name: 'Correct' }))
  const correcting = () => screen.queryByText(/You're correcting your message/)
  const reply = () => screen.getByRole('textbox', { name: 'Reply' })
  const both = { ...thread, replies: [...thread.replies, message(20, 'human', '05T10:00', 'Another one of mine')] }

  beforeEach(async () => {
    opened('/p/shop/channels/product/1')
    gets(sent({ thread: both }))
    await correct(1)
    await waitFor(() => expect(reply().textContent).toMatch(/gift cards/))
    fetch.mockReturnValueOnce(new Promise<Response>(resolve => { answers = resolve }))
    await userEvent.click(within(reply().closest<HTMLElement>('.box')!).getByRole('button', { name: 'Send' }))
    expect(posted('post')).toHaveLength(1)
  })
  const later = () => new Promise(resolve => setTimeout(resolve, 20))
  const answered = () => act(async () => {
    await later() // the editor of a box that is gone ends a moment after it
    answers(new Response('{}'))
    await later()
  })

  test('leaves another one open that you began meanwhile', async () => {
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await correct(20)
    await answered()
    expect(correcting()).not.toBeNull()
    expect(reply().textContent).toBe('Another one of mine')
  })

  test('is over when you come back to its page', async () => {
    act(() => go('/p/shop/channels/dev'))
    gets(sent({ channel: 'dev' }))
    await answered()
    act(() => go('/p/shop/channels/product/1'))
    gets(sent({ thread: both }))
    expect(correcting()).toBeNull()
    expect(reply().textContent).toBe('')
  })
})

describe('the board', () => {
  const shows = (page: Partial<BoardPage> = {}): Sent => ({ shell, page: { ...board, ...page } })

  test('a ticket opens beside its board and closes again', async () => {
    opened('/p/shop/board/epics')
    gets(shows())
    expect(document.title).toBe('Board · shop')
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Board')
    await userEvent.click(screen.getByRole('link', { name: /Gift cards by email/ }))
    expect(Connection.last.page).toBe('/p/shop/board/epics/18')
    gets(shows({ ticket: epic }))
    expect(document.title).toBe('#18 Gift cards by email · shop')
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Board')
    await userEvent.click(within(screen.getByRole('complementary', { name: 'Epic #18' })).getByRole('button', { name: 'Close' }))
    expect(location.pathname).toBe('/p/shop/board/epics')
  })

  test('the address of a ticket leads to its board, and back passes over it', () => {
    opened('/p/shop/tickets/42?message=60')
    expect(Connection.last.page).toBe('/p/shop/tickets/42')
    const before = history.length
    gets(shows({ level: 'tasks', ticket: task }))
    expect(location.pathname + location.search).toBe('/p/shop/board/tasks/42?message=60')
    expect(history.length).toBe(before)
  })

  test('the levels have boards of their own', async () => {
    opened('/p/shop/board/epics/18')
    gets(shows({ ticket: epic }))
    await userEvent.click(screen.getByRole('button', { name: 'Stories' }))
    expect(location.pathname).toBe('/p/shop/board/stories')
    gets(shows({ level: 'stories' }))
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Board')
  })

  test('more finished ones stay while you open a ticket, and are not in the address', async () => {
    opened('/p/shop/board/epics')
    gets(shows())
    await userEvent.click(screen.getByRole('button', { name: 'Show 4 more' }))
    expect(Connection.last.page).toBe('/p/shop/board/epics?done=5')
    expect(location.search).toBe('')
    act(() => go('/p/shop/board/epics/18'))
    expect(Connection.last.page).toBe('/p/shop/board/epics/18?done=5')
    act(() => go('/p/shop/board/tasks'))
    expect(Connection.last.page).toBe('/p/shop/board/tasks')
  })

  test('a comment is written on the ticket, corrected there, and what others wrote is read', async () => {
    opened('/p/shop/board/epics/18')
    gets(shows({ ticket: { ...epic, unread_to: 61 } }))
    expect(seen()).toMatchObject([{ project: 'shop', place: { channel: null, thread: null, ticket: 18 }, until: 61 }])
    const box = () => screen.getByRole('textbox', { name: 'Leave a comment…' })
    await userEvent.click(within(document.querySelector<HTMLElement>('[data-message="60"]')!).getByRole('button', { name: 'Correct' }))
    await waitFor(() => expect(box().textContent).toMatch(/our logo/))
    await userEvent.click(within(box().closest<HTMLElement>('.box')!).getByRole('button', { name: 'Send' }))
    expect(posted('post')).toMatchObject([{ project: 'shop', place: { channel: null, thread: null, ticket: 18 }, replaces: 60 }])
    await waitFor(() => expect(box().textContent).toBe(''))
  })

  test('another ticket has another box', () => {
    opened('/p/shop/board/epics/18')
    gets(shows({ ticket: epic }))
    const before = screen.getByRole('textbox')
    act(() => go('/p/shop/board/epics/22'))
    gets(shows({ ticket: waits }))
    expect(screen.getByRole('textbox')).not.toBe(before)
    gets(shows({ ticket: { ...waits, can_write: false, note: 'You can only read here.' } }))
    expect(screen.queryByRole('textbox')).toBeNull()
  })
})

describe('Activity', () => {
  const shows = (page: ActivityPage = activity): Sent => ({ shell, page })

  test('a ticket opens beside the list, where you answer it, and closes again', async () => {
    opened('/activity')
    gets(shows())
    expect(document.title).toBe('Activity')
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Activity4')
    await userEvent.click(screen.getByRole('link', { name: /Question on #22/ }))
    expect(Connection.last.page).toBe('/activity/shop/61')
    gets(shows(question))
    expect(screen.getByRole('link', { current: 'page' }).textContent).toBe('Activity4')
    expect(document.querySelector('[data-message="61"]')!.className).toMatch(/highlighted/)
    expect(seen()).toMatchObject([{ project: 'shop', place: { channel: null, thread: null, ticket: 22 }, until: 61 }])
    const box = screen.getByRole('textbox', { name: 'Leave a comment…' })
    await userEvent.click(within(document.querySelector<HTMLElement>('[data-message="61"]')!).getByRole('button', { name: 'React with 👀' }))
    expect(posted('react')).toMatchObject([{ project: 'shop', message: 61 }])
    expect(box).toBeTruthy()
    await userEvent.click(within(screen.getByRole('complementary', { name: 'Epic #22' })).getByRole('button', { name: 'Close' }))
    expect(location.pathname).toBe('/activity')
  })

  test('a message opens in its thread, also one without an answer, and is read', () => {
    opened('/activity/shop/55')
    gets(shows(tag))
    expect(within(screen.getByRole('complementary', { name: 'Thread' })).getByRole('textbox', { name: 'Reply' })).toBeTruthy()
    expect(seen()).toMatchObject([{ project: 'shop', place: { channel: 'dev', thread: 55, ticket: null }, until: 55 }])
  })

  test('opening the list alone reads nothing', () => {
    opened('/activity')
    gets(shows())
    expect(seen()).toEqual([])
  })

  test('older items stay while you open one', async () => {
    opened('/activity')
    gets(shows({ ...activity, more: true }))
    await userEvent.click(screen.getByRole('button', { name: 'Show older ones' }))
    expect(Connection.last.page).toBe('/activity?items=109')
    act(() => go('/activity/shop/55'))
    expect(Connection.last.page).toBe('/activity/shop/55?items=109')
  })
})

test('the address of a message highlights it', () => {
  opened('/p/shop/channels/product/1?message=3')
  gets(sent({ thread }))
  const pane = screen.getByRole('complementary', { name: 'Thread' })
  expect([...pane.querySelectorAll('.highlighted')].map(one => one.getAttribute('data-message'))).toEqual(['3'])
})

test('the page of an employee leads to its runs, and is the current entry', () => {
  opened('/p/shop/employees/coder')
  gets({ shell, page: coder })
  expect(document.title).toBe('coder · shop')
  expect(within(screen.getByRole('navigation')).getByRole('link', { current: 'page' }).textContent).toContain('coder')
  expect(screen.getByRole('region', { name: 'Now' })).toBeTruthy()
})

test('the workflow has an address for each level and each ticket, and is one entry', async () => {
  opened('/p/shop/workflow/epic?ticket=18')
  expect(Connection.last.page).toBe('/p/shop/workflow/epic?ticket=18')
  gets({ shell, page: ofGiftCards })
  expect(document.title).toBe('Workflow of #18 · shop')
  expect(document.querySelector('.sidebar [aria-current=page]')!.textContent).toBe('Workflow')
  await userEvent.click(screen.getByRole('button', { name: 'Task' }))
  expect(location.pathname + location.search).toBe('/p/shop/workflow/task')
  gets({ shell, page: workflow('task') })
  expect(document.title).toBe('Workflow · shop')
  expect(document.querySelector('.sidebar [aria-current=page]')!.textContent).toBe('Workflow')
})

test('a run shows earlier ones on demand, and a link to a file is left to the browser', async () => {
  opened('/p/shop/runs/43')
  gets({ shell, page: { ...building, more: true, said: [tool(1, 'Run ls', 'ls', 'much', { all_output: 1 })] } })
  expect(document.title).toBe('coder builds #46 · shop')
  await userEvent.click(screen.getByRole('button', { name: 'Show earlier ones' }))
  expect(Connection.last.page).toBe('/p/shop/runs/43?lines=1000')
  await userEvent.click(document.querySelector('.tool summary')!)
  const link = await screen.findByRole('link', { name: 'Show all of it' })
  let prevented = true
  const last = (event: Event) => { prevented = event.defaultPrevented; event.preventDefault() } // jsdom can't open it
  window.addEventListener('click', last)
  await userEvent.click(link)
  window.removeEventListener('click', last)
  expect(prevented).toBe(false)
  expect(location.pathname).toBe('/p/shop/runs/43')
})

test('adding a project leads to its import', async () => {
  opened('/add')
  gets({ shell, page: { page: 'add' } })
  expect(document.title).toBe('Add a project')
  fetch.mockImplementation(async to => new Response(JSON.stringify(to === '/api/add' ? { project: 'bakery' } : { branches: ['main'], usual: 'main' })))
  await userEvent.type(screen.getByRole('textbox', { name: 'Address' }), 'git@example.com:bakery{Enter}')
  await screen.findByRole('combobox', { name: 'Branch' })
  await userEvent.click(screen.getByRole('button', { name: 'Add project' }))
  await waitFor(() => expect(location.pathname).toBe('/p/bakery/import'))
  expect(Connection.last.page).toBe('/p/bakery/import')
  gets({ shell: { ...shell, project: 'bakery', note: 'bakery is being imported.', note_leads_to: 'import' }, page: importing })
  expect(document.title).toBe('Import · bakery')
  expect(screen.queryByText('bakery is being imported.')).toBeNull() // the page says it
})

test('what an import asks is answered on its page', async () => {
  opened('/p/bakery/import')
  gets({ shell, page: asks })
  screen.getByRole('textbox', { name: 'Your answer' }).focus()
  await userEvent.keyboard('It is there now')
  await userEvent.click(screen.getByRole('button', { name: 'Send' }))
  const [to, { body }] = fetch.mock.calls.at(-1) as [string, { body: string }]
  expect([to, JSON.parse(body)]).toEqual(['/api/answer_import', { project: 'bakery', text: 'It is there now' }])
})
