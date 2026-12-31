import { Editor, type JSONContent } from '@tiptap/core'
import { afterAll, describe, expect, test } from 'vitest'
import { extensions, Holder } from './keys'
import { shown, written } from './markdown'

const editor = new Editor({ extensions: extensions(new Holder()), injectCSS: false })
afterAll(() => editor.destroy())
const read = (text: string) => shown(text, text => editor.markdown!.parse(text))
const text = (text: string, ...marks: string[]): JSONContent => ({ type: 'text', text, marks: marks.map(type => ({ type })) })
const says = (...content: JSONContent[]) => written({ type: 'doc', content: [{ type: 'paragraph', content }] })

describe('what is read is sent as it was', () => {
  test.each([
    'Hello', '2 * 3 * 4', 'a_b_c', '<b>', '<b>not bold</b> & more', '1. x', '3. x\n4. y', '- a\n- b\n  - c\n- d', '* a\n* b', '- [ ] a\n- [x] b',
    '- a\n\n- b', 'one\ntwo\n\nthree\n\n\nfour', 'text\n- a\n- b\n\nmore', '# Title\n\ntext', '> quoted\n> more\n\nmine',
    '```ts\nconst a = `b`\n\n\nconst c = 1\n```', '```\n# no title\n```\nafter', '````\n```\n````', '**bold**, *slanted*, ~~gone~~ and `code`',
    '_so_ and __so__', '**bold *both***', '[a link](https://example.org/a?b=c)', 'https://example.org/a_b_c', '<https://example.org>', '\\*no\\*',
    '| a | b |\n|---|---|\n| 1 | 2 |', '---', 'a\n---', '&nbsp; &amp;', '![x](https://example.org/x.png)', '@qa-lead see #12', '    four spaces', '**', 'a  \nb',
    '1) x', '`` a`b ``', '***', '- ', '#', '[ ]', '[^1]: note', 'Title\n===',
  ])('%j', markdown => {
    expect(written(read(markdown))).toBe(markdown.trimEnd())
  })
})

test('Markdown is shown with its formatting', () => {
  expect(read('**bold**').content![0]!.content![0]!.marks![0]!.type).toBe('bold')
  expect(read('Hello\n\n- a\n- b').content!.map(({ type }) => type)).toEqual(['paragraph', 'paragraph', 'bulletList'])
})

test('nothing of an unknown text gets lost, and that part alone stays plain', () => {
  const { content } = read('<b>x</b>\n\n**bold**')
  expect(content![0]!.content).toEqual([{ type: 'text', text: '<b>x</b>' }])
  expect(content![2]!.content![0]!.marks![0]!.type).toBe('bold')
})

test('spaces at the edge of formatting go outside', () => {
  expect(says(text('a'), text(' b ', 'bold'), text('c'))).toBe('a **b** c')
  expect(says(text('a', 'bold'), text(' ', 'bold'), text('b'))).toBe('**a** b')
  expect(says(text('a b', 'bold'), text(' ', 'bold'))).toBe('**a b**')
})

test('formatting within another one is closed in the right order', () => {
  expect(says(text('a ', 'italic'), text('b', 'italic', 'bold'), text(' c', 'italic'))).toBe('*a **b** c*')
  expect(says(text('a', 'bold', 'italic'), text('b', 'italic'))).toBe('***a**b*')
})

test('code can have backticks in it', () => {
  expect(says(text('a`b', 'code'))).toBe('`` a`b ``')
  expect(written({ type: 'doc', content: [{ type: 'codeBlock', content: [text('```\nx')] }] })).toBe('````\n```\nx\n````')
})

test('a block of code that was ended as in a file has no third fence', () => {
  expect(written({ type: 'doc', content: [{ type: 'codeBlock', attrs: { language: 'ts' }, content: [text('x\n```')] }] })).toBe('```ts\nx\n```')
})

test('what follows a list stays outside of it', () => {
  const item = { type: 'listItem', content: [{ type: 'paragraph', content: [text('a')] }] }
  const after = { type: 'paragraph', content: [text('b')] }
  expect(written({ type: 'doc', content: [{ type: 'bulletList', content: [item] }, after] })).toBe('- a\n\nb')
})
