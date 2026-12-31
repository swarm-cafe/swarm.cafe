// What a message has besides Markdown: tags, numbers of tickets, and each line stays one.
// Tables, lists of tasks, ~~gone~~ and bare addresses come from remark-gfm, which has to be there first.
// It works on the tree that react-markdown has read, so what is in code or in a link stays as it is.

import { path } from '../app/addresses'

/** A tag as the server folds it, and the page it leads to. Null: it leads nowhere. */
export type Names = Record<string, string | null>

export interface Node { type: string, value?: string, children?: Node[], data?: { hName: string, hProperties: Record<string, string | string[]> } }

// the same as in chat/text.py, which finds whom a message is for
const FOUND = new RegExp([
  /(?<![\p{L}\p{M}\p{N}_@/.+-])@(?<tag>[\p{L}\p{M}\p{N}_]+(?:\.?-+[\p{L}\p{M}\p{N}_]+)*)/u,
  /(?<![\p{L}\p{M}\p{N}_#/&])#(?<ticket>[0-9]{1,18})(?![\p{L}\p{M}\p{N}_])/u,
  /(?<line>\n)/,
].map(one => one.source).join('|'), 'gu')
const AS_THEY_ARE = new Set(['link', 'linkReference', 'definition', 'code', 'inlineCode', 'html'])

export function withOurs({ names, project }: { names: Names, project: string | null }) {
  const inText = (text: string): Node[] => {
    const parts: Node[] = []
    let end = 0
    for (const found of text.matchAll(FOUND)) {
      const is = ours(found[0], found.groups!)
      if (is === null) continue
      if (found.index > end) parts.push({ type: 'text', value: text.slice(end, found.index) })
      parts.push(is)
      end = found.index + found[0].length
    }
    if (end < text.length) parts.push({ type: 'text', value: text.slice(end) })
    return parts
  }
  const ours = (written: string, { tag, ticket }: Record<string, string | undefined>): Node | null => {
    if (ticket !== undefined) return project === null ? null : link(written, 'ticket', path({ page: 'ticket', project, ticket: Number(ticket), message: null }))
    if (tag === undefined) return { type: 'break' }
    const its = folded(tag)
    if (its === 'human') return link(written, 'tag me', null)
    return Object.hasOwn(names, its) ? link(written, 'tag', names[its]!) : null
  }
  const inside = (node: Node): void => {
    node.children = node.children?.flatMap(child => {
      if (child.type === 'text') return inText(child.value ?? '')
      if (!AS_THEY_ARE.has(child.type)) inside(child)
      return [child]
    })
  }
  return inside
}

/** As `folded` in chat/text.py. JavaScript has nothing like Python's `casefold`, which makes ss of ß. */
export function folded(name: string): string {
  const letters = [...name.normalize('NFC')].map(one =>
    one === 'ı' ? one : /\p{Script=Cherokee}/u.test(one) ? one.toUpperCase() : one.toLowerCase().toUpperCase().toLowerCase())
  return letters.join('').normalize('NFC')
}

/** `data-to` instead of an address: those that somebody wrote are looked at, and these are ours. */
const link = (text: string, className: string, to: string | null): Node => ({
  type: 'emphasis', // `data` makes something else of it
  data: { hName: to === null ? 'span' : 'a', hProperties: { className: className.split(' '), ...to !== null && { 'data-to': to } } },
  children: [{ type: 'text', value: text }],
})

/** Everything but these is no link. The browser would do something else with it than open a website. */
export function clickable(url: string): string {
  return /^(?:https?:\/\/|mailto:)/i.test(url) ? url : ''
}
