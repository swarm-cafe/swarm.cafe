import { render } from '@testing-library/react'
import { expect, test } from 'vitest'
import { Markdown } from './Markdown'

const names = { ada: '/p/shop/employees/Ada', 'qa-lead': '/p/shop/employees/QA%20lead', 'jürgen': '/p/shop/employees/J%C3%BCrgen', assistant: null }
const shown = (text: string, project: string | null = 'shop') =>
  render(<Markdown text={text} project={project} names={names} />).container.querySelector('.md')!

const hostile = [
  '<script>window.hit=1</script>',
  '<img src=x onerror="window.hit=1">',
  '[x](javascript:window.hit=1)',
  '![p](https://example.com/p.png)',
  '<iframe src="https://example.com"></iframe>',
  '[y](data:text/html,<script>1</script>)',
]

test.each(hostile)('%s stays a text', text => {
  const md = shown(text)
  expect(md.querySelector('script, img, iframe, a')).toBeNull()
  expect(md.textContent).not.toBe('')
  expect((window as { hit?: number }).hit).toBeUndefined()
})

test('HTML is shown as it was written', () => {
  expect(shown('<script>window.hit=1</script>').textContent).toContain('<script>window.hit=1</script>')
  expect(shown('a <b>bold</b> word').textContent).toBe('a <b>bold</b> word')
})

test('a picture is its description', () => {
  expect(shown('![the new page](https://example.com/p.png)').textContent).toBe('[image: the new page]')
})

test.each([['https://example.com/a?b=c', true], ['http://example.com', true], ['mailto:ada@example.com', true],
  ['JavaScript:alert(1)', false], ['vbscript:x', false], ['file:///etc/passwd', false], ['/settings/accounts', false], ['//example.com', false], ['#top', false]])(
  'a link to %s can be clicked: %s', (address, can) => {
    const md = shown(`[here](${address})`)
    expect(md.querySelector('a')?.getAttribute('href') ?? null).toBe(can ? address : null)
    expect(md.textContent).toBe('here')
  })

test('a link of another website opens in a tab of its own, one of the swarm does not', () => {
  const away = shown('[here](https://example.com)').querySelector('a')!
  expect([away.target, away.rel]).toEqual(['_blank', 'noopener noreferrer'])
  expect(shown(`[here](${location.origin}/p/shop/tickets/3)`).querySelector('a')!.target).toBe('')
})

test('a bare address is a link, without what ends the sentence', () => {
  const md = shown('See https://example.com/x?y=1#12, please (or https://example.org).')
  expect([...md.querySelectorAll('a')].map(a => a.getAttribute('href'))).toEqual(['https://example.com/x?y=1#12', 'https://example.org'])
  expect(md.textContent).toBe('See https://example.com/x?y=1#12, please (or https://example.org).')
})

test('the number of a ticket leads to it', () => {
  const md = shown('#12 waits for #7, not for a#3 or #4b')
  expect([...md.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])).toEqual(
    [['#12', '/p/shop/tickets/12'], ['#7', '/p/shop/tickets/7']])
  expect(shown('see #12', null).querySelector('a')).toBeNull()
})

test('a tag leads to the employee, whatever its name', () => {
  const md = shown('@ada, @QA-lead and @Jürgen: ask @human, not @nobody or me@ada.example')
  expect([...md.querySelectorAll('.tag')].map(tag => [tag.textContent, tag.getAttribute('href')])).toEqual([
    ['@ada', '/p/shop/employees/Ada'], ['@QA-lead', '/p/shop/employees/QA%20lead'], ['@Jürgen', '/p/shop/employees/J%C3%BCrgen'], ['@human', null]])
  expect(md.querySelector('.tag.me')!.textContent).toBe('@human')
  expect(shown('@assistant hello', null).querySelector('span.tag')!.textContent).toBe('@assistant')
})

test('a tag is folded as the server does it', () => {
  const its = { 'gross-strauss': '/1', 'σίσυφοσ': '/2', 'ılgaz': '/3' }
  const md = render(<Markdown text="@Groß-Strauß @GROSS-STRAUSS @Σίσυφος @ΣΊΣΥΦΟΣ @ılgaz" project="shop" names={its} />).container
  expect([...md.querySelectorAll('.tag')].map(tag => tag.getAttribute('href'))).toEqual(['/1', '/1', '/2', '/2', '/3'])
})

test('a table is one, with its tags and tickets, and scrolls by itself', () => {
  const md = shown('| Who | Costs |\n|:--|--:|\n| @ada | #12 |\n| <b>x</b> | [y](javascript:alert(1)) |')
  expect(md.querySelector('.scrolls > table')).not.toBeNull()
  expect([...md.querySelectorAll('th')].map(th => th.textContent)).toEqual(['Who', 'Costs'])
  expect([...md.querySelectorAll('td a')].map(a => a.getAttribute('href'))).toEqual(['/p/shop/employees/Ada', '/p/shop/tickets/12'])
  expect([...md.querySelectorAll('td')].slice(2).map(td => td.textContent)).toEqual(['<b>x</b>', 'y'])
  expect(md.querySelectorAll('td')[1]!.className).toBe('right')
  expect(md.querySelector('[style]')).toBeNull()
})

test('a list of tasks shows what is done, and nobody can change it', () => {
  const boxes = [...shown('- [x] sold\n- [ ] sent to @ada').querySelectorAll('input')]
  expect(boxes.map(box => [box.type, box.checked, box.disabled])).toEqual([['checkbox', true, true], ['checkbox', false, true]])
})

test('an address of this computer or in bold is a link too, and one ~ is only that', () => {
  const md = shown('**https://example.com/a** and http://localhost:4747/p/shop/tickets/3, from ~5~ to me@ada.example')
  expect([...md.querySelectorAll('a')].map(a => a.getAttribute('href'))).toEqual(
    ['https://example.com/a', 'http://localhost:4747/p/shop/tickets/3', 'mailto:me@ada.example'])
  expect(md.querySelector('del')).toBeNull()
})

test('a footnote leads nowhere, since another message can have the same one', () => {
  const md = shown('Sold[^1]\n\n[^1]: In May')
  expect(md.querySelector('a')).toBeNull()
  expect(md.textContent).toMatch(/^Sold1\s*Footnotes\s*In May\s*$/)
})

test('what is in code or in a link stays as it is', () => {
  expect(shown('`@ada #12`').querySelector('a, .tag')).toBeNull()
  expect(shown('```\n@ada #12\nhttps://example.com\n```').querySelector('a, .tag')).toBeNull()
  expect(shown('[@ada #12](https://example.com)').querySelectorAll('a, .tag')).toHaveLength(1)
})

test('formatting works, and each line stays one', () => {
  const md = shown('**bold** _it_ ~~gone @ada~~ `code`\nsecond line\n\n- a\n- b\n\n> said\n\n# Title')
  for (const kind of ['strong', 'em', 'del .tag', 'code', 'br', 'li', 'blockquote', 'h1']) expect(md.querySelector(kind), kind).not.toBeNull()
})
