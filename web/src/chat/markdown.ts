// Between what the message box shows and the Markdown that is sent. Employees read that, so it's what was typed.
import type { JSONContent } from '@tiptap/core'

type Marks = NonNullable<JSONContent['marks']>
type Mark = Marks[number]

/** The Markdown of what is in the box. */
export function written(doc: JSONContent): string {
  return exactly(doc).replace(/^(?:[ \t]*\n)+/, '').trimEnd()
}

/** The same with the empty lines and the spaces around it. */
export const exactly = (doc: JSONContent): string => blocks(doc.content ?? []).join('\n')

/** What the box shows of a Markdown. Whatever would be sent as something else than it was, stays plain text.
 * `parse`: as Tiptap reads it. */
export function shown(markdown: string, parse: (markdown: string) => JSONContent): JSONContent {
  const doc = { type: 'doc', content: parts(markdown.trimEnd()).flatMap(part => understood(part, parse)) }
  return written(doc) === written(plain(markdown)) ? doc : plain(markdown)
}

const line = (text: string): JSONContent => ({ type: 'paragraph', ...text && { content: [{ type: 'text', text }] } })
/** Each line as it's written, without any formatting. */
export const plain = (markdown: string): JSONContent => ({ type: 'doc', content: markdown.trimEnd().split('\n').map(line) })

function understood(part: string, parse: (markdown: string) => JSONContent): JSONContent[] {
  if (part === '') return [line('')]
  const { content = [] } = parse(part)
  return written({ content }) === part ? content : plain(part).content!
}

/** What stands between empty lines, and an empty text for each of those. A block of code stays whole. */
function parts(markdown: string): string[] {
  const found: string[] = []
  let part: string[] = [], fence: string | null = null
  for (const one of markdown.split('\n')) {
    const mark: string | undefined = /^ {0,3}(`{3,}|~{3,})/.exec(one)?.[1]
    if (fence === null && one === '') {
      if (part.length > 0) found.push(part.join('\n'))
      found.push('')
      part = []
      continue
    }
    if (mark && fence === null) fence = mark
    else if (mark && fence !== null && mark.startsWith(fence) && one.trim() === mark) fence = null
    part.push(one)
  }
  if (part.length > 0) found.push(part.join('\n'))
  return found
}

// ---- blocks ----------------------------------------------------------------------------------------------------------

/** Its lines. Null is an empty line that nobody typed: it keeps two blocks apart. */
function blocks(nodes: JSONContent[]): (string | null)[] {
  const last = nodes.findLastIndex(node => !isEmpty(node))
  return nodes.flatMap((node, at) => [
    ...at > 0 && apart(nodes[at - 1]!, node) ? [null] : [],
    ...node.attrs?.open && at === last ? opened(node) : block(node),
  ])
}

const isEmpty = (node: JSONContent) => node.type === 'paragraph' && !node.content?.length

/** Whether the second one would become a part of the first one without an empty line between them. */
function apart(before: JSONContent, node: JSONContent): boolean {
  if (isEmpty(before) || isEmpty(node) || node.attrs?.under) return false
  if (['bulletList', 'orderedList', 'blockquote'].includes(before.type!)) return before.type === node.type || node.type === 'paragraph'
  if (before.type !== 'paragraph') return false
  return node.type === 'horizontalRule' || node.type === 'orderedList' && (node.attrs?.start ?? 1) !== 1
}

function block(node: JSONContent): (string | null)[] {
  const content = node.content ?? []
  switch (node.type) {
    case 'heading': return [`${'#'.repeat(node.attrs!.level as number)} ${inline(content)}`]
    case 'horizontalRule': return ['---']
    case 'blockquote': return blocks(content).flatMap(one => one === null ? ['>'] : one.split('\n').map(one => `> ${one}`))
    case 'bulletList': return content.flatMap(item => behind(`${node.attrs?.sign as string | undefined ?? '-'} `, item))
    case 'orderedList': return content.flatMap((item, at) => behind(`${(node.attrs?.start as number ?? 1) + at}. `, item))
    case 'codeBlock': return code(textOf(node), languageOf(node)).split('\n')
    default: return [inline(content)]
  }
}

function behind(mark: string, item: JSONContent): string[] {
  const [first = '', ...others] = blocks(item.content ?? []).map(one => one ?? '').join('\n').split('\n')
  return [mark + first, ...others.map(one => one && ' '.repeat(mark.length) + one)]
}

const textOf = (node: JSONContent) => (node.content ?? []).map(({ text }) => text).join('')
const languageOf = (node: JSONContent) => node.attrs?.language as string | null ?? ''

/** A block of code that you began with a typed fence, and that has no end yet. So it goes on to the end of the text. */
const opened = (node: JSONContent) => [`\`\`\`${languageOf(node)}`, ...textOf(node).split('\n')]

/** Whether it's sent as it was typed, now that a fence ends it. */
export const endsAsTyped = (node: JSONContent): boolean => opened(node).join('\n') === code(textOf(node), languageOf(node))

function code(text: string, language: string): string {
  const its = text.replace(/\n```$/, '') // somebody ended the block as in a file
  const fence = '`'.repeat(Math.max(3, longest(its, /^ {0,3}(`{3,})[ \t]*$/gm) + 1))
  return `${fence}${language}\n${its}\n${fence}`
}

const longest = (text: string, ticks: RegExp) => Math.max(0, ...[...text.matchAll(ticks)].map(found => found[1]!.length))

// ---- within a line ---------------------------------------------------------------------------------------------------

/** Spaces at the edge of something bold go outside, since it wouldn't be bold with them. */
function inline(nodes: JSONContent[]): string {
  let text = '', spaces = ''
  let open: Mark[] = []
  const close = (left: Mark[]) => {
    text += open.slice(left.length).reverse().map(end).join('')
    open = left
  }
  nodes.forEach((node, at) => {
    const { marks = [] } = node
    const isCode = marks.some(({ type }) => type === 'code')
    const its = node.type === 'mention' ? `@${node.attrs!.id}` : node.type === 'hardBreak' ? '\n' : node.text ?? ''
    if (!isCode && !its.trim()) {
      const ends = open.findIndex(mark => !has(marks, mark))
      if (ends >= 0) close(open.slice(0, ends))
      spaces += its
      return
    }
    const wanted = marks.filter(mark => mark.type !== 'code' && !(mark.type === 'link' && itself(mark, nodes, at)))
    let kept = 0
    while (kept < open.length && has(wanted, open[kept]!)) kept++
    close(open.slice(0, kept))
    const [, before, middle, after] = isCode ? ['', '', quoted(its), ''] : /^(\s*)([^]*?)(\s*)$/.exec(its)!
    text += spaces + before
    const lasts = (mark: Mark) => nodes.slice(at).findIndex(({ marks = [] }) => !has(marks, mark)) >>> 0
    const more = wanted.filter(mark => !has(open, mark)).sort((one, other) => lasts(other) - lasts(one))
    text += more.map(begin).join('') + middle
    open = [...open, ...more]
    spaces = after!
  })
  close([])
  return text + spaces
}

const has = (marks: Marks, mark: Mark) => marks.some(({ type, attrs }) => type === mark.type && attrs?.href === mark.attrs?.href)

const SIGNS: Record<string, string> = { bold: '**', italic: '*', strike: '~~' }
const sign = ({ type, attrs }: Mark) => attrs?.sign as string | undefined ?? SIGNS[type] ?? ''
const begin = (mark: Mark) => mark.type === 'link' ? '[' : sign(mark)
const end = (mark: Mark) => mark.type === 'link' ? `](${address(mark.attrs!.href as string)})` : sign(mark)
const address = (href: string) => /[\s()]/.test(href) ? `<${href}>` : href

/** Whether all of the link's text is its address. Then it needs no sign that it's a link. */
function itself(link: Mark, nodes: JSONContent[], at: number): boolean {
  const its = (one: JSONContent | undefined) => one !== undefined && has(one.marks ?? [], link)
  let from = at, to = at
  while (its(nodes[from - 1])) from--
  while (its(nodes[to + 1])) to++
  return nodes.slice(from, to + 1).map(({ text }) => text).join('') === link.attrs!.href
}

function quoted(text: string): string {
  const ticks = '`'.repeat(longest(text, /(`+)/g) + 1)
  const room = ticks.length > 1 || /^ .* $/.test(text) ? ' ' : ''
  return ticks + room + text + room + ticks
}
