import { expect, test } from 'vitest'
import { live, parse, path, type Address } from './addresses'

const names = ['help', 'QA lead', 'Jürgen', 'a#b', 'a/b', '100%', 'a?b&c']

const addresses: Address[] = [
  { page: 'home' },
  { page: 'activity', project: null, item: null },
  { page: 'activity', project: null, item: '12' },
  { page: 'add' },
  { page: 'help', thread: null, message: null },
  { page: 'help', thread: 7, message: 9 },
  { page: 'run', project: null, run: '12' },
  { page: 'settings', project: null, name: 'accounts' },
  ...names.flatMap((name): Address[] => [
    { page: 'channel', project: name, channel: name, thread: null, message: null },
    { page: 'channel', project: 'shop', channel: name, thread: 12, message: 14 },
    { page: 'board', project: name, level: 'epics', ticket: null, message: null },
    { page: 'board', project: name, level: 'tasks', ticket: 18, message: 20 },
    { page: 'ticket', project: name, ticket: 12, message: null },
    { page: 'ticket', project: name, ticket: 12, message: 14 },
    { page: 'workflow', project: name, level: 'story', ticket: null },
    { page: 'workflow', project: name, level: 'task', ticket: 42 },
    { page: 'import', project: name },
    { page: 'activity', project: name, item: '12' },
    { page: 'activity', project: name, item: 'ticket-12' },
    { page: 'employee', project: 'shop', name },
    { page: 'run', project: name, run: 'import-3' },
    { page: 'settings', project: name, name: 'team' },
  ]),
]

test.each(addresses.map(address => [path(address), address] as const))('%s leads to its page again', (written, address) => {
  expect(parse(written)).toEqual(address)
  expect(written).toMatch(/^\/[\x21-\x7e]*$/)
  expect(new URL(written, 'http://localhost:4747').pathname + new URL(written, 'http://localhost:4747').search).toBe(written)
})

test('each page has the address that the others know', () => {
  expect(path({ page: 'channel', project: 'shop', channel: 'product', thread: 7, message: null })).toBe('/p/shop/channels/product/7')
  expect(path({ page: 'employee', project: 'shop', name: 'QA lead' })).toBe('/p/shop/employees/QA%20lead')
  expect(path({ page: 'board', project: 'shop', level: 'epics', ticket: null, message: null })).toBe('/p/shop/board/epics')
  expect(path({ page: 'settings', project: 'shop', name: 'team' })).toBe('/settings/p/shop/team')
  expect(path({ page: 'import', project: 'shop' })).toBe('/p/shop/import')
  expect(path({ page: 'activity', project: 'shop', item: 'ticket-22' })).toBe('/activity/shop/ticket-22')
  expect(path({ page: 'activity', project: null, item: '7' })).toBe('/activity/-/7')
  expect(path({ page: 'activity', project: 'help', item: '7' })).toBe('/activity/help/7')
})

test.each(['/nowhere', '/p/shop', '/p//import', '/p/shop/import/1', '/p/shop/channels', '/p/shop/channels/dev/one', '/p/shop/channels/dev/1/2', '/help/x', '/p/%E0/channels/x', '/p/shop/board/other', '/p/shop/tickets/0x1', '/activity/shop', '/activity/shop/x', '/activity/shop/ticket-'])(
  '%s is no page', written => expect(parse(written)).toBeNull())

test('what is highlighted is not asked for, but older threads are', () => {
  const address: Address = { page: 'channel', project: 'shop', channel: 'dev', thread: 7, message: 9 }
  expect(live(address, null)).toBe('/p/shop/channels/dev/7')
  expect(live(address, 200)).toBe('/p/shop/channels/dev/7?before=200')
  expect(live({ page: 'home' }, null)).toBe('/help')
  expect(live({ page: 'workflow', project: 'shop', level: 'epic', ticket: 18 }, null)).toBe('/p/shop/workflow/epic?ticket=18')
  expect(live({ page: 'ticket', project: 'shop', ticket: 12, message: 14 }, null)).toBe('/p/shop/tickets/12')
  const board: Address = { page: 'board', project: 'shop', level: 'epics', ticket: null, message: null }
  expect(live(board, null, { done: 40, cancelled: 60 })).toBe('/p/shop/board/epics?done=40&cancelled=60')
})
