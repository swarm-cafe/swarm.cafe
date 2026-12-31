import { expect, test } from 'vitest'
import { ago, clock, dayLabel, long, narrow, when } from './time'
import { short } from '../parts/Avatar'

const time = new Date('2026-01-05T10:00:00Z')

test.each([['product manager', 'PM'], ['dev lead', 'DL'], ['coder', 'C'], ['QA lead', 'QA'], ['CI agent', 'CI'], ['Ada', 'A'], ['Jürgen', 'J'], ['human', 'You']])(
  '%s is %s on a small picture', (name, letters) => expect(short(name)).toBe(letters))

test('times are said as people do', () => {
  expect(ago('2026-01-05T09:59:50Z', time)).toBe('just now')
  expect(ago('2026-01-05T09:40:00Z', time)).toBe('20 min ago')
  expect(ago('2026-01-05T07:00:00Z', time)).toBe('3 h ago')
  expect(ago('2026-01-01T10:00:00Z', time)).toBe('4 d ago')
  expect(dayLabel('2026-01-05T09:00:00Z', time)).toBe('Today')
  expect(dayLabel('2026-01-04T10:00:00Z', time)).toBe('Yesterday')
  expect(dayLabel('2025-12-24T10:00:00Z', time)).toMatch(/2025/)
  expect(narrow('2026-01-05T09:05:00Z')).toMatch(/^\d\d?:05$/)
  expect(when('2026-01-05T09:05:00Z', time)).toBe(clock('2026-01-05T09:05:00Z'))
  expect(when('2026-01-04T09:05:00Z', time)).toMatch(/4.*:05/)
  expect(when('2025-12-24T09:05:00Z', time)).toMatch(/2025.*:05/)
  expect(clock('2026-01-05T09:05:00Z')).toMatch(/\d\d?:05/)
})

test.each([['10:00:20', 'less than a minute'], ['10:12:00', '12 min'], ['11:00:00', '1 h'], ['12:05:00', '2 h 5 min'], ['09:59:00', 'less than a minute']])(
  'from 10:00:00 to %s it is %s', (to, words) => expect(long('2026-01-05T10:00:00Z', `2026-01-05T${to}Z`)).toBe(words))
