import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { shell } from '../chat/made-up'
import type { Sent } from '../data'
import * as browser from './browser'
import { Connection } from './connection'
import { useLive } from './live'

const sent = (why: string, version = '1'): Sent => ({ shell: { ...shell, version }, page: { page: 'missing', why, leads_to: null } })
let seen: DocumentVisibilityState

const looks = (state: DocumentVisibilityState) => act(() => {
  seen = state
  document.dispatchEvent(new Event('visibilitychange'))
})

beforeEach(() => {
  seen = 'visible'
  Connection.all = []
  Connection.sends = null
  vi.stubGlobal('EventSource', Connection)
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => seen)
  localStorage.clear()
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

test('it shows what the server sends, again and again', () => {
  const { result } = renderHook(() => useLive('/p/shop/channels/QA%20lead'))
  expect(result.current).toEqual({ sent: null, lost: false })
  expect(Connection.last.url.pathname).toBe('/live')
  expect(Connection.last.page).toBe('/p/shop/channels/QA%20lead')
  act(() => Connection.last.gets(sent('one')))
  expect(result.current.sent).toEqual(sent('one'))
  act(() => Connection.last.gets(sent('two')))
  expect(result.current.sent).toEqual(sent('two'))
  expect(Connection.all).toHaveLength(1)
})

test('only a visible tab is connected', () => {
  const { result, unmount } = renderHook(() => useLive('/help'))
  act(() => Connection.last.gets(sent('one')))
  looks('hidden')
  expect(Connection.last.open).toBe(false)
  expect(result.current).toEqual({ sent: sent('one'), lost: false })
  looks('visible')
  expect(Connection.all).toHaveLength(2)
  expect(Connection.last.open).toBe(true)
  looks('visible')
  expect(Connection.all).toHaveLength(2)
  unmount()
  expect(Connection.last.open).toBe(false)
})

test('a tab that is opened in the background connects once you look at it', () => {
  seen = 'hidden'
  renderHook(() => useLive('/help'))
  expect(Connection.all).toHaveLength(0)
  looks('visible')
  expect(Connection.all).toHaveLength(1)
})

test('a lost connection keeps the content and says so, until it is back', () => {
  const { result } = renderHook(() => useLive('/help'))
  act(() => Connection.last.gets(sent('one')))
  act(() => Connection.last.breaks())
  expect(result.current).toEqual({ sent: sent('one'), lost: true })
  act(() => Connection.last.gets(sent('one')))
  expect(result.current.lost).toBe(false)
})

test('it connects again when the browser gave up', () => {
  vi.useFakeTimers()
  const { result, unmount } = renderHook(() => useLive('/help'))
  act(() => Connection.last.breaks(true))
  expect(result.current.lost).toBe(true)
  act(() => { vi.advanceTimersByTime(2000) })
  expect(Connection.all).toHaveLength(2)
  act(() => Connection.last.breaks(true))
  unmount()
  act(() => { vi.advanceTimersByTime(5000) })
  expect(Connection.all).toHaveLength(2)
})

test('another page keeps the old content until its own is there', () => {
  const { result, rerender } = renderHook(({ at }) => useLive(at), { initialProps: { at: '/help' } })
  act(() => Connection.last.gets(sent('one')))
  const first = Connection.last
  rerender({ at: '/p/shop/channels/dev' })
  expect(first.open).toBe(false)
  expect(result.current.sent).toEqual(sent('one'))
  expect(Connection.last.page).toBe('/p/shop/channels/dev')
})

test('a new version of the swarm loads the page again', () => {
  const reload = vi.spyOn(browser.page, 'reload').mockImplementation(() => {})
  const { rerender } = renderHook(({ at }) => useLive(at), { initialProps: { at: '/help' } })
  act(() => Connection.last.gets(sent('one')))
  rerender({ at: '/activity' })
  act(() => Connection.last.gets(sent('two')))
  expect(reload).not.toHaveBeenCalled()
  act(() => Connection.last.gets(sent('three', '2')))
  expect(reload).toHaveBeenCalledTimes(1)
})

test('it says which project you looked at last', () => {
  browser.remember('blog')
  renderHook(() => useLive('/help'))
  expect(Connection.last.url.searchParams.get('project')).toBe('blog')
})
