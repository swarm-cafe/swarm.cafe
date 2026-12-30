import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Editor } from '@tiptap/core'
import type { ComponentProps } from 'react'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'
import { Refused } from '../app/api'
import type { PostGiven } from '../data'
import { message, shell } from './made-up'
import { MessageBox } from './MessageBox'

const known = { employees: [...shell.employees, { name: 'Jürgen', tag: 'jürgen' }], channels: shell.channels.map(({ name }) => name) }
const place = { channel: 'product', thread: null, ticket: null }
let onSend: ReturnType<typeof vi.fn<(given: PostGiven) => Promise<unknown>>>
let tickets: { id: number, level: string, title: string }[]
let asked: string[]

beforeEach(() => {
  sessionStorage.clear()
  onSend = vi.fn(async () => {})
  tickets = []
  asked = []
  vi.stubGlobal('fetch', async (to: string) => {
    asked.push(to)
    return new Response(JSON.stringify({ tickets }))
  })
})
afterEach(() => vi.unstubAllGlobals())

const opened = (more: Partial<ComponentProps<typeof MessageBox>> = {}) =>
  render(<MessageBox project="shop" place={place} hint="Message #product" known={known} onSend={onSend} {...more} />)
const box = () => screen.getByRole('textbox', { name: 'Message #product' })
const editor = () => (box() as unknown as { editor: Editor }).editor
const press = (key: string, more: KeyboardEventInit = {}) => act(async () => { fireEvent.keyDown(box(), { key, ...more }) })

/** As ProseMirror gets it from a browser, one character after the other. A new line is Shift+Enter. */
async function type(text: string) {
  await waitFor(() => expect(document.activeElement).toBe(box())) // it takes the focus by itself, a moment later
  for (const one of text) await act(async () => typed(one))
}
function typed(one: string) {
  const { view } = editor()
  if (one === '\n') {
    fireEvent.keyDown(view.dom, { key: 'Enter', shiftKey: true })
    return
  }
  const { from, to } = view.state.selection
  const put = () => view.state.tr.insertText(one, from, to)
  if (!view.someProp('handleTextInput', takes => takes(view, from, to, one, put))) view.dispatch(put())
}
const sent = () => onSend.mock.calls.map(([{ text }]) => text)
const options = () => screen.queryAllByRole('option').map(({ textContent }) => textContent)

describe('what is typed is what is sent', () => {
  test.each([
    '2 * 3 * 4', 'a_b_c', '<b>', '1. x', 'a * b* c', 'src/**/x and my_file', 'x < y && y > z', '_so_ and *so* and __so__ and **so**', '~~gone~~ `a_b`',
    'one\ntwo', 'one\n\ntwo', '# Title', '[a link](https://example.org/a_b)', 'see https://example.org/a_b now', '\\*no\\*', '(`x`)', '3. x', '> quoted',
    '#12 and #general', '"@coder"', '* a', '+ 5 percent', '- a', 'so\n* a', '  - a', '*** a', '*** ', '___ ', '~~~ ', '~~~ts x', '---',
    // formatting within code
    '`from x import __version__ now`', '`x *a* y`', '`x ~~a~~ y`', '`x [a](https://example.org) y`', '`x *a* y', '`a` and *b* and `c *d* e`',
    // lines that only begin like something else
    '--- a/file', 'a\n---', '---\nx', '```ts x', '  > a', '01. x', '#\ta',
    // a new line in a list, a quote or a title says nothing that you didn't type
    '- a\nb', '- a\n- b', '- a\n\nb', '- a\n* b', '1. a\n2. b', '1. a\n1. b', 'a\n3. b', '> a\nb', '> a\n> b', '> \na', '> - a\n> b', '# a\nb', '- \na',
    // blocks of code, ended or not
    '```\na', '```ts\na\n```', '```\n```\na', '```\n\n```\na', '```\n  ```a\n```\nb', '```\n  ```\n```\nb', '> ```\na', '- a\n```\n```\nb', '**```**\na',
    '**a** **b**', '**a _b_** c', '*a [b](https://example.org)* c', '[a](https://example.org)[b](https://example.org)',
  ])('%j', async text => {
    opened()
    await type(text)
    await press('Enter', { ctrlKey: true })
    expect(sent()).toEqual([text.trimEnd()])
  })

  // For a longer search: TEXTS=5000 SEED=2 npx vitest run src/chat/MessageBox.test.tsx -t 'whatever'
  test('whatever is typed', async () => {
    const { TEXTS = '400', SEED = '1' } = process.env
    const pieces = ['*', '_', '~~', '**', '__', '`', '```', '#', '>', '-', '+', '1.', '2.', '01.', '[', '](', ')', '<b>', '---', ' ', ' ', ' ', '  ', '\n', '\n', '\n', '\n  ',
      'word', 'a', 'grün', 'Öl', '@coder', '#12', 'https://example.org/a_b', '\n- ', '\n> ', '\n1. ', '\n```\n', '\\', '!',
      '**b**', '*i* ', ' _i_', '~~s~~', '`c`', '[l](https://example.org)', '\n+ ', '\n## ', '\n2. ']
    let state = Number(SEED)
    const random = (below: number) => { // the same texts every time
      state = state + 0x6D2B79F5 | 0
      let mixed = Math.imul(state ^ state >>> 15, 1 | state)
      mixed = mixed + Math.imul(mixed ^ mixed >>> 7, 61 | mixed) ^ mixed
      return ((mixed ^ mixed >>> 14) >>> 0) % below
    }
    opened()
    await type('')
    const wrong: { typed: string, sent: string | undefined }[] = []
    for (let count = 0; count < Number(TEXTS); count++) {
      const text = Array.from({ length: 2 + random(14) }, () => pieces[random(pieces.length)]).join('')
      if (!text.trim()) continue
      onSend.mockClear()
      act(() => { for (const one of text) typed(one) })
      await press('Enter', { ctrlKey: true })
      if (sent()[0]?.trim() !== text.trim()) wrong.push({ typed: text, sent: sent()[0] })
      expect(editor().isEmpty).toBe(true)
    }
    wrong.sort((one, other) => one.typed.length - other.typed.length)
    expect(wrong.slice(0, 20)).toEqual([])
  }, 600_000)

  test('a list', async () => {
    opened()
    await type('- one')
    await press('Enter')
    await type('two')
    await press('Enter')
    await press('Enter') // on an empty line, it ends the list
    await type('after it')
    await press('Enter')
    expect(sent()).toEqual(['- one\n- two\n\nafter it'])
  })

  test('Shift+Enter in the middle of a list begins an item', async () => {
    opened()
    await type('- one two\n- three')
    act(() => { editor().commands.setTextSelection(6) })
    await type('\n')
    await press('Enter', { ctrlKey: true })
    expect(sent()).toEqual(['- one\n-  two\n- three'])
  })

  test('lists with other signs, each with its own', async () => {
    opened()
    await type('* one')
    await press('Enter')
    await type('two')
    expect(box().querySelectorAll('ul li')).toHaveLength(2)
    await press('Enter')
    await press('Enter')
    await type('+ three')
    await press('Enter', { ctrlKey: true })
    expect(sent()).toEqual(['* one\n* two\n\n+ three'])
  })

  test('a block of code', async () => {
    opened()
    await type('```ts')
    await press('Enter')
    await type('const a_b = 2 * 3 * 4')
    await press('Enter')
    await type('# **x**')
    await press('Enter')
    await type('```')
    await press('Enter')
    await type('after it')
    expect(onSend).not.toHaveBeenCalled()
    await press('Enter')
    expect(sent()).toEqual(['```ts\nconst a_b = 2 * 3 * 4\n# **x**\n```\nafter it'])
  })

  test('a text that was pasted', async () => {
    opened()
    const pasted = 'Look:\r\n\r\n- <b>a</b>\r\n- 2 * 3 * 4\r\n\r\n**all**'
    await act(async () => { fireEvent.paste(box(), { clipboardData: { getData: (kind: string) => kind === 'text/plain' ? pasted : '' } }) })
    await press('Enter', { ctrlKey: true })
    expect(sent()).toEqual([pasted.replaceAll('\r', '')])
  })
})

describe('a text that is pasted into a line', () => {
  const pastes = (text: string) => act(async () => { fireEvent.paste(box(), { clipboardData: { getData: (kind: string) => kind === 'text/plain' ? text : '' } }) })
  test.each([
    ['one', 'say one now'],
    ['one **two**', 'say one **two** now'],
    ['one\ntwo', 'say one\ntwo now'],
    ['one\n\ntwo', 'say one\n\ntwo now'],
    ['- a\n- b', 'say - a\n- b now'],
    ['# Title\ntext', 'say # Title\ntext now'],
    ['```\ncode\n```', 'say ```\ncode\n``` now'],
  ])('%j adds no line break that is not in it', async (text, all) => {
    opened()
    await type('say  now')
    await act(async () => { editor().commands.setTextSelection(5) })
    await pastes(text)
    await press('Enter', { ctrlKey: true })
    expect(sent()).toEqual([all])
  })
})

test('you see the formatting while you type', async () => {
  opened()
  await type('**bold** and `code`')
  expect(box().querySelector('strong')?.textContent).toBe('bold')
  expect(box().querySelector('code')?.textContent).toBe('code')
  await userEvent.click(screen.getByRole('button', { name: 'List' }))
  expect(box().querySelector('ul li')).toBeTruthy()
})

test.each([
  ['**bold**', 'strong', 'bold'], ['__bold__', 'strong', 'bold'], ['so *italic*', 'em', 'italic'], ['_italic_', 'em', 'italic'], ['~~gone~~', 's', 'gone'],
  ['see `a *b* c`', 'code', 'a *b* c'], ['[here](https://example.org)', 'a[href="https://example.org"]', 'here'],
  ['- item', 'ul li', 'item'], ['* item', 'ul li', 'item'], ['1. item', 'ol li', 'item'], ['a\n- b\n- item', 'ul li + li', 'item'], ['1. a\n2. item', 'ol li + li', 'item'],
  ['> quote', 'blockquote', 'quote'], ['> a\n> quote', 'blockquote p + p', 'quote'], ['## Title', 'h2', 'Title'], ['```ts\ncode', 'pre code', 'code'],
  ['**a** **b** *c*', 'strong + strong', 'b'], ['- a **b**', 'li strong', 'b'],
])('%j is shown with its formatting while you type', async (text, where, what) => {
  opened()
  await type(text)
  expect(box().querySelector(where)?.textContent).toBe(what)
})

test('Enter sends and empties the box, and nothing is sent without a text', async () => {
  opened()
  await press('Enter')
  await type('  ')
  await press('Enter')
  expect(onSend).not.toHaveBeenCalled()
  await type('Hello')
  await press('Enter')
  expect(onSend.mock.calls[0]![0]).toMatchObject({ project: 'shop', place, text: '  Hello', replaces: null })
  await waitFor(() => expect(box().textContent).toBe(''))
  expect(sessionStorage).toHaveLength(0)
})

test('Ctrl+Enter also sends in a list and in code', async () => {
  opened()
  await type('- one')
  await press('Enter', { ctrlKey: true })
  await waitFor(() => expect(box().textContent).toBe(''))
  await type('```')
  await press('Enter')
  await type('x')
  await press('Enter', { ctrlKey: true })
  expect(sent()).toEqual(['- one', '```\nx\n```'])
})

describe('suggestions', () => {
  test('of employees, whose tag is written', async () => {
    opened()
    await type('Ask @')
    expect(options()).toHaveLength(6)
    await type('lea')
    expect(options()).toEqual(['DLdev lead@dev-lead', 'QAQA lead@qa-lead'])
    await press('ArrowDown')
    await press('Enter')
    expect(onSend).not.toHaveBeenCalled()
    expect(options()).toEqual([])
    await type('and @JÜ')
    await userEvent.click(screen.getByRole('option'))
    await press('Enter')
    expect(sent()).toEqual(['Ask @qa-lead and @jürgen'])
  })

  test('of tickets and channels', async () => {
    tickets = [{ id: 1, level: 'epic', title: 'Gift cards' }, { id: 12, level: 'story', title: 'Cards by email' }]
    opened()
    await type('See #1')
    await waitFor(() => expect(options()).toEqual(['#1Gift cards', '#12Cards by email']))
    expect(asked).toEqual(['/api/suggestions?project=shop&typed=1'])
    await press('ArrowDown')
    await press('Tab')
    tickets = []
    await type('in #pro')
    expect(options()).toEqual(['#product'])
    await press('Enter')
    await press('Enter')
    expect(sent()).toEqual(['See #12 in #product'])
  })

  test('Enter sends what is complete already', async () => {
    opened()
    await type('@coder')
    expect(options()).toEqual(['Ccoder@coder'])
    await press('Enter')
    expect(sent()).toEqual(['@coder'])
  })

  test('Enter takes the one you moved to, also when another is complete already', async () => {
    tickets = [{ id: 1, level: 'epic', title: 'Gift cards' }, { id: 12, level: 'story', title: 'Cards by email' }]
    opened({ known: { ...known, employees: [{ name: 'dev', tag: 'dev' }, { name: 'dev lead', tag: 'dev-lead' }] } })
    await type('See #1')
    await waitFor(() => expect(options()).toHaveLength(2))
    await press('ArrowDown')
    await press('Enter')
    await type('@dev')
    expect(options()).toHaveLength(2)
    await press('ArrowDown')
    await press('Enter')
    expect(sent()).toEqual([])
    await type('and #1')
    await waitFor(() => expect(options()).toHaveLength(2))
    await press('ArrowDown')
    await press('ArrowUp') // back on what is there already
    await press('Enter')
    expect(sent()).toEqual(['See #12 @dev-lead and #1'])
  })

  test('none for a # with a space, which begins a heading', async () => {
    opened()
    await type('#')
    expect(options()).toEqual([])
    await type(' Title')
    expect(box().querySelector('h1')?.textContent).toBe('Title')
  })

  test('Escape closes them, and there are none in code', async () => {
    opened()
    await type('@co')
    await press('Escape')
    expect(options()).toEqual([])
    await press('Enter')
    expect(sent()).toEqual(['@co'])
    await waitFor(() => expect(box().textContent).toBe(''))
    await type('```')
    await press('Enter')
    await type('@co')
    expect(options()).toEqual([])
  })

  test('nothing is asked for in #help, which has no tickets', async () => {
    opened({ project: null, known: { employees: [{ name: 'assistant', tag: 'assistant' }], channels: [] } })
    await type('#1 @')
    expect(asked).toEqual([])
    expect(options()).toEqual(['Aassistant@assistant'])
  })
})

describe('what could not be sent', () => {
  test('stays in the box with the reason', async () => {
    onSend.mockRejectedValueOnce(new Refused('nobody has the tag @codr', null, 409))
    opened()
    await type('@codr go **on**')
    await press('Enter')
    expect((await screen.findByRole('alert')).textContent).toBe('Nobody has the tag @codr')
    expect(box().textContent).toBe('@codr go on')
    await press('Enter')
    await waitFor(() => expect(box().textContent).toBe(''))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  test('keeps its ID, so that it is never there twice, until you change it', async () => {
    onSend.mockRejectedValue(new TypeError('Failed to fetch'))
    const { unmount } = opened()
    await type('Hello')
    await press('Enter')
    expect((await screen.findByRole('alert')).textContent).toMatch(/never there twice/)
    unmount()
    opened()
    await waitFor(() => expect(box().textContent).toBe('Hello'))
    await press('Enter')
    await waitFor(() => expect(editor().isEditable).toBe(true))
    await type('!')
    await press('Enter')
    const ids = onSend.mock.calls.map(([{ id }]) => id)
    expect(ids).toHaveLength(3)
    expect(ids[0]).toBe(ids[1])
    expect(ids[2]).not.toBe(ids[1])
  })

  test('is there again when you come back, for each place', async () => {
    const { unmount } = opened()
    await type('- a **list**')
    unmount()
    const other = opened({ place: { ...place, thread: 3 } })
    expect(box().textContent).toBe('')
    other.unmount()
    opened()
    await waitFor(() => expect(box().querySelector('li strong')?.textContent).toBe('list'))
  })

  describe('when you leave the page before the answer and come back', () => {
    let done: () => void, fails: (why: Error) => void
    beforeEach(async () => {
      onSend.mockImplementationOnce(() => new Promise<void>((resolve, reject) => { done = resolve; fails = reject }))
      const { unmount } = opened()
      await type('Hello')
      await press('Enter')
      unmount()
      opened()
      await waitFor(() => expect(box().textContent).toBe('Hello'))
      await press('Enter')
      expect(sent()).toEqual(['Hello'])
      expect(editor().isEditable).toBe(false)
    })

    test('it is gone from the box once it was sent', async () => {
      await act(async () => done())
      expect(box().textContent).toBe('')
      expect(editor().isEditable).toBe(true)
      expect(sessionStorage).toHaveLength(0)
    })

    test('it stays with the reason when it was refused', async () => {
      await act(async () => fails(new Refused('nobody has the tag @codr', null, 409)))
      expect(screen.getByRole('alert').textContent).toBe('Nobody has the tag @codr')
      expect(box().textContent).toBe('Hello')
      expect(editor().isEditable).toBe(true)
    })
  })

  test('says why when you come back, also when the refusal came while you were away', async () => {
    let refuses: (error: Error) => void = () => {}
    onSend.mockReturnValueOnce(new Promise((_, reject) => { refuses = reject }))
    const { unmount } = opened()
    await type('Hello')
    await press('Enter')
    unmount()
    await act(async () => { refuses(new Refused('the swarm is stopping', null, 409)) })
    const again = opened()
    expect((await screen.findByRole('alert')).textContent).toBe('The swarm is stopping')
    expect(box().textContent).toBe('Hello')
    await waitFor(() => expect(document.activeElement).toBe(box()))
    await press('Enter')
    expect(screen.queryByRole('alert')).toBeNull()
    again.unmount()
    opened()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  test('is sent once, however often you press Enter', async () => {
    let done = () => {}
    onSend.mockImplementation(() => new Promise<void>(resolve => { done = resolve }))
    opened()
    await type('Hello')
    await press('Enter')
    await press('Enter')
    expect(sent()).toEqual(['Hello'])
    expect(editor().isEditable).toBe(false)
    await act(async () => done())
    expect(editor().isEditable).toBe(true)
  })
})

test('a correction begins with the old text and says what it replaces', async () => {
  const onLeave = vi.fn()
  opened({ corrects: message(7, 'human', '05T09:00', 'In **three** <b>years</b>'), onLeave })
  await waitFor(() => expect(box().textContent).toContain('years'))
  await type('!')
  await press('Enter')
  expect(onSend.mock.calls[0]![0]).toMatchObject({ text: 'In **three** <b>years</b>!', replaces: 7 })
  await waitFor(() => expect(onLeave).toHaveBeenCalled())
})

test('what is sent in a box without a correction ends none', async () => {
  const onLeave = vi.fn()
  opened({ onLeave })
  await type('Hello')
  await press('Enter')
  await waitFor(() => expect(box().textContent).toBe(''))
  expect(onLeave).not.toHaveBeenCalled()
})

test('a link is added to what is selected, and only an address can be one', async () => {
  opened()
  await type('here')
  act(() => { editor().commands.selectAll() })
  await userEvent.click(screen.getByRole('button', { name: 'Link' }))
  const address = screen.getByRole('textbox', { name: 'Address of the link' })
  await userEvent.type(address, 'javascript:alert(1){Enter}')
  expect(within(address.parentElement!).getByRole('button', { name: 'Add' }).hasAttribute('disabled')).toBe(true)
  await userEvent.clear(address)
  await userEvent.type(address, 'https://example.org{Enter}')
  await press('Enter')
  expect(sent()).toEqual(['[here](https://example.org)'])
})
