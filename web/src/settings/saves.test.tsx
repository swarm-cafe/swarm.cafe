import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { SettingValue } from '../data'
import { repositories, settings } from './made-up'
import { useSaves, type Way } from './saves'

let fetch: ReturnType<typeof vi.fn>
const sent = () => fetch.mock.calls.map(([, { body }]) => { const { path, seen } = JSON.parse(body as string); return [path, seen] as unknown })
const page = (seen: string) => settings(repositories, { seen })
const saves = () => {
  const { result, rerender } = renderHook(({ seen }) => useSaves(page(seen), { current: null }), { initialProps: { seen: 'one' } })
  /** all at once, as fast clicks */
  const does = (...changes: [Way, SettingValue, adds?: 'adds'][]) => act(() => Promise.all(changes.map(change => result.current.set(...change))))
  return { result, does, shows: (seen: string) => rerender({ seen }) }
}
beforeEach(() => {
  let number = 1
  fetch = vi.fn(async () => new Response(JSON.stringify({ seen: `next ${number++}` })))
  vi.stubGlobal('fetch', fetch)
})
afterEach(() => vi.unstubAllGlobals())

test.each(['repositories', 'employees'])('once one of the %s is gone, a number from before is never sent', async list => {
  const { result, does, shows } = saves()
  expect(await does([[list, 1], null], [[list, 1], null], [[list, 2, 'name'], 'x'], [['approval'], 'owner'])).toEqual(['saved', 'changed', 'changed', 'saved'])
  expect(sent()).toEqual([[[list, 1], 'one'], [['approval'], 'next 1']])
  expect(await does([[list, 2, 'name'], 'x'])).toEqual(['changed']) // the page still shows the old ones
  expect(result.current.renumbers).toBe(true)
  shows('next 2')
  expect(result.current.renumbers).toBe(false)
  expect(await does([[list, 1, 'name'], 'x'])).toEqual(['saved'])
})

const answers = (...contents: string[]) => contents.forEach(seen => fetch.mockImplementationOnce(async () => new Response(JSON.stringify({ seen }))))
const grace = { name: 'Grace', role: 'coder' }

test('an employee who is added, removed and added again: the file has its earlier contents again', async () => {
  const { result, does, shows } = saves()
  answers('with her', 'one', 'with her')
  await does([['employees', 2], grace, 'adds'])
  shows('with her')
  await does([['employees', 2], null])
  expect(result.current.renumbers).toBe(true)
  shows('one')
  expect(result.current.renumbers).toBe(false)
  expect(await does([['employees', 2], grace, 'adds'])).toEqual(['saved'])
  shows('with her')
  expect(result.current.renumbers).toBe(false)
  expect(await does([['employees', 2, 'name'], 'x'])).toEqual(['saved'])
})

test('the last employee is removed, and the same one added again', async () => {
  const { result, does, shows } = saves()
  answers('without her', 'one')
  await does([['employees', 1], null])
  expect(result.current.renumbers).toBe(true)
  shows('without her')
  expect(result.current.renumbers).toBe(false)
  await does([['employees', 1], grace, 'adds'])
  shows('one')
  expect(result.current.renumbers).toBe(false)
  expect(await does([['employees', 1, 'name'], 'x'])).toEqual(['saved'])
})

test('a second one is only added once the page shows the first, whose number it would get', async () => {
  const { result, does, shows } = saves()
  const ada = { name: 'Ada', role: 'coder' }
  expect(await does([['employees', 2], grace, 'adds'], [['employees', 2], ada, 'adds'])).toEqual(['saved', 'changed'])
  expect(await does([['employees', 2], ada, 'adds'])).toEqual(['changed'])
  expect(sent()).toEqual([[['employees', 2], 'one']])
  expect(result.current.renumbers).toBe(true)
  shows('next 1')
  expect(result.current.renumbers).toBe(false)
  expect(await does([['employees', 3], ada, 'adds'])).toEqual(['saved'])
})

test('the numbers are still the old ones while the page only has a change from before the removal', async () => {
  const { result, does, shows } = saves()
  await does([['approval'], 'owner'], [['employees', 0], null])
  shows('next 1')
  expect(result.current.renumbers).toBe(true)
  shows('next 2')
  expect(result.current.renumbers).toBe(false)
})

/** The page gets this content while the first of two changes waits for its answer. */
async function meanwhile(shown: string, answer: Response, first: [Way, SettingValue], second: [Way, SettingValue]) {
  const { result, shows } = saves()
  let answers = () => {}
  fetch.mockImplementationOnce(() => new Promise(done => { answers = () => done(answer) }))
  let ended: Promise<string[]> = Promise.resolve([])
  await act(async () => { ended = Promise.all([first, second].map(([path, value]) => result.current.set(path, value))) })
  shows(shown)
  return act(() => { answers(); return ended })
}

test('a number stays right after other changes, also when the page gets them before the answer', async () => {
  expect(await meanwhile('next', new Response('{"seen":"next"}'), [['repositories', 0, 'name'], 'x'], [['repositories', 1, 'needs'], []])).toEqual(['saved', 'saved'])
  expect(sent()).toEqual([[['repositories', 0, 'name'], 'one'], [['repositories', 1, 'needs'], 'next']])
})

test('a number that waited while somebody else changed the file is not sent', async () => {
  const refused = new Response('{"error":"The file was changed meanwhile. This is how it is now","field":null}', { status: 409 })
  expect(await meanwhile('by hand', refused, [['approval'], 'owner'], [['repositories', 1, 'name'], 'x'])).toEqual(['changed', 'changed'])
  expect(sent()).toHaveLength(1)
})
