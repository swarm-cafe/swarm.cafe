import { afterEach, expect, test, vi } from 'vitest'
import { Refused, write } from './api'

const answers = (status: number, content: unknown) => {
  const fetch = vi.fn(async () => new Response(typeof content === 'string' ? content : JSON.stringify(content), { status }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}
afterEach(() => vi.unstubAllGlobals())

test('it sends what you did and gives back the answer', async () => {
  const fetch = answers(200, { message: 7 })
  expect(await write('post', { text: 'Hello' })).toEqual({ message: 7 })
  expect(fetch).toHaveBeenCalledWith('/api/post', expect.objectContaining({ method: 'POST', body: '{"text":"Hello"}' }))
})

test.each([400, 409])('a refusal says why and where (%s)', async status => {
  answers(status, { error: 'text: it is empty', field: 'text' })
  const refused = await write('post', {}).catch((error: unknown) => error)
  expect(refused).toBeInstanceOf(Refused)
  expect(refused).toMatchObject({ message: 'text: it is empty', field: 'text', status })
})

test('what is no answer of the swarm is no refusal', async () => {
  answers(502, 'Bad gateway')
  const failed = await write('post', {}).catch((error: unknown) => error)
  expect(failed).toBeInstanceOf(Error)
  expect(failed).not.toBeInstanceOf(Refused)
})
