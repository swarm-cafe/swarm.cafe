// What the keys do in the message box, and how what you type gets its look.
import { Extension, InputRule, markInputRule, textblockTypeInputRule, wrappingInputRule, type Editor, type InputRuleMatch } from '@tiptap/core'
import Mention from '@tiptap/extension-mention'
import { Markdown } from '@tiptap/markdown'
import type { Node } from '@tiptap/pm/model'
import { TextSelection } from '@tiptap/pm/state'
import { liftTarget } from '@tiptap/pm/transform'
import StarterKit from '@tiptap/starter-kit'
import type { SuggestionProps } from '@tiptap/suggestion'
import { endsAsTyped, exactly } from './markdown'
import { clickable } from './text'

/** What is typed after one of these signs. `insert` puts something in its place. */
export interface Asked { sign: '@' | '#', typed: string, insert: (what: string) => void }

/** What the box does. It's asked each time, as it can change. */
export interface Box {
  send: () => void
  asks: (asked: Asked | null) => void
  /** Enter takes the selected suggestion. False: there is none, or it's there already */
  takes: () => boolean
  /** any other key, while something is suggested */
  presses: (key: string) => boolean
}

/** It's asked by Tiptap, which keeps what it was made with. */
export class Holder {
  does: Box = { send: () => {}, asks: () => {}, takes: () => false, presses: () => false }
  becomes(does: Box): void { this.does = does }
}

const FENCE = /^```([\w+#.-]*)$/

/** A line that begins a block of code, or ends the one it's in. `open`: only another fence ends what is sent. */
function fence(editor: Editor, open: boolean): boolean {
  const { $from } = editor.state.selection
  const text = $from.parent.textContent
  if (editor.isActive('codeBlock')) {
    if ($from.parentOffset !== text.length || !/(?:^|\n)```$/.test(text)) return false
    if ($from.parent.attrs.open && !endsAsTyped($from.parent.toJSON())) return asLines(editor)
    const from = $from.pos - Math.min(4, text.length)
    return editor.chain().deleteRange({ from, to: $from.pos }).updateAttributes('codeBlock', { open: false }).exitCode().run()
  }
  const begins = $from.parent.type.name === 'paragraph' ? FENCE.exec(exactly({ content: [$from.parent.toJSON()] })) : null
  if (!begins || open && $from.depth > 1) return false
  return editor.chain().deleteRange({ from: $from.start(), to: $from.end() })
    .setNode('codeBlock', { language: begins[1] || null, open }).run()
}

/** A block of code that would be sent with other fences than you typed becomes plain text, and a line begins after it. */
function asLines(editor: Editor): boolean {
  const { state: { tr, schema, selection: { $from } }, view } = editor
  const lines = [`\`\`\`${$from.parent.attrs.language ?? ''}`, ...$from.parent.textContent.split('\n'), '']
  tr.replaceWith($from.before(), $from.after(), lines.map(line => schema.nodes.paragraph!.create({ under: true }, line ? schema.text(line) : null)))
  const end = $from.before() + lines.reduce((size, line) => size + line.length + 2, 0)
  view.dispatch(tr.setSelection(TextSelection.create(tr.doc, end - 1)).scrollIntoView())
  return true
}

/** Begins a line with nothing before it. At the end of a list or a quote it's outside of that, since you typed no sign for it. */
function line(editor: Editor): boolean {
  const { state, view } = editor
  const tr = state.tr.deleteSelection()
  const { $from } = tr.selection
  for (let depth = 1; depth < $from.depth; depth++) if ($from.index(depth) < $from.node(depth).childCount - 1) return false
  const marks = state.storedMarks ?? ($from.parentOffset > 0 ? $from.marks() : [])
  tr.split($from.pos, $from.depth)
  let $at = tr.doc.resolve($from.pos + 2 * $from.depth)
  while ($at.depth > 1) {
    const range = $at.blockRange()!, target = liftTarget(range)
    if (target === null) return false
    const steps = tr.steps.length
    tr.lift(range, target)
    $at = tr.doc.resolve(tr.mapping.slice(steps).map($at.pos))
  }
  tr.setNodeMarkup($at.before(), state.schema.nodes.paragraph, { under: $from.depth > 1 })
  tr.setSelection(TextSelection.create(tr.doc, $at.pos))
  tr.ensureMarks(marks.filter(({ type }) => editor.extensionManager.splittableMarks.includes(type.name)))
  view.dispatch(tr.scrollIntoView())
  return true
}

const keys = (box: Holder) => Extension.create({
  name: 'keys',
  priority: 1000, // before what Tiptap does with Enter
  addKeyboardShortcuts() {
    const sends = () => { box.does.send(); return true }
    return {
      Enter: ({ editor }) => {
        if (box.does.takes() || fence(editor, false)) return true
        if (editor.isActive('codeBlock') || editor.isActive('listItem')) return false
        return sends()
      },
      'Shift-Enter': ({ editor }) => fence(editor, true) || editor.commands.newlineInCode() || line(editor) || editor.commands.first(({ commands }) => [
        () => commands.splitListItem('listItem'),
        () => commands.splitBlock(),
      ]),
      'Mod-Enter': sends,
      'Ctrl-Enter': sends,
    }
  },
})

/** Whether a piece of code has begun in this line and hasn't ended. Nothing in it is formatting. */
const inCode = (text: string) => text.replace(/(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)/g, '').includes('`')

/** A text between two signs, where the first one begins a word. */
function signed(sign: string, not: string) {
  const find = new RegExp(`(?:^|\\s)${sign}(?!\\s)([^${not}]*[^${not}\\s])${sign}$`)
  return (text: string): InputRuleMatch | null => {
    const found = find.exec(text)
    return found && !inCode(text.slice(0, found.index)) ? { index: found.index, text: found[0], replaceWith: found[1]! } : null
  }
}

function link(text: string): InputRuleMatch | null {
  const found = /(?<![!\\])\[([^[\]]*[^[\]\s][^[\]]*)\]\(([^\s()]+)\)$/.exec(text)
  if (!found || !clickable(found[2]!) || inCode(text.slice(0, found.index))) return null
  return { index: found.index, text: found[0], replaceWith: found[1]!, data: { href: found[2] } }
}

/** Formatting only shows what you type. A rule after which something else would be sent does nothing. */
const faithful = ({ find, handler }: InputRule) => new InputRule({
  find,
  handler: props => {
    if (handler(props) === null) return null
    const { tr } = props.state
    const text = (doc: Node) => exactly(doc.toJSON())
    if (text(tr.doc) !== text(tr.before)) return null
    // what comes next looks like what was before the first sign, also when something within ends here too
    const sign = props.range.from + props.match[0].search(/\S/)
    tr.setStoredMarks(tr.before.resolve(sign).nodeAfter?.marks ?? [])
  },
})

// All rules are here. Tiptap's own ones make something slanted of `2 * 3 * 4`, and send `_x_` as `*x*`, `* x` as `- x` and
// `~~~ ` as a fence of backticks
const looks = Extension.create({
  name: 'looks',
  addGlobalAttributes: () => [
    { types: ['bold', 'italic'], attributes: { sign: { default: undefined, rendered: false } } },
    { types: ['bulletList'], attributes: { sign: { default: '-', rendered: false } } },
    // a line right after a list or a quote
    { types: ['paragraph'], attributes: { under: { default: false, rendered: false, keepOnSplit: false } } },
    // begun with a typed fence that has no second one yet
    { types: ['codeBlock'], attributes: { open: { default: false, rendered: false } } },
  ],
  addInputRules() {
    const { bold, italic, strike, code, link: linked } = this.editor.schema.marks
    const { bulletList, orderedList, blockquote, heading } = this.editor.schema.nodes
    const rule = (type: typeof bold, sign: string, not: string, attributes = {}) =>
      markInputRule({ find: signed(sign, not), type: type!, getAttributes: () => attributes })
    return [
      rule(bold, '\\*\\*', '*'), rule(bold, '__', '_', { sign: '__' }),
      rule(italic, '\\*', '*'), rule(italic, '_', '_', { sign: '_' }),
      rule(strike, '~~', '~'), rule(code, '`', '`'),
      markInputRule({ find: link, type: linked!, getAttributes: ({ data }) => data! }),
      wrappingInputRule({
        find: /^([-+*]) $/,
        type: bulletList!,
        getAttributes: ([, sign]) => ({ sign }),
        joinPredicate: ([, sign], before) => before.attrs.sign === sign,
      }),
      wrappingInputRule({
        find: /^(\d{1,9})\. $/,
        type: orderedList!,
        getAttributes: ([, start]) => ({ start: Number(start) }),
        joinPredicate: ([, start], before) => before.attrs.start + before.childCount === Number(start),
      }),
      wrappingInputRule({ find: /^> $/, type: blockquote! }),
      textblockTypeInputRule({ find: /^(#{1,6}) $/, type: heading!, getAttributes: ([, signs]) => ({ level: signs!.length }) }),
    ].map(faithful)
  },
})

/** `@` and `#`. A tag becomes one piece, and a channel or a ticket stays a text. */
function suggests(box: Holder, sign: Asked['sign']) {
  const asked = ({ query, command }: SuggestionProps): Asked => ({ sign, typed: query, insert: command })
  return {
    char: sign,
    allowedPrefixes: [' ', '(', '"', '\''],
    allow: ({ editor }: { editor: Editor }) => !editor.isActive('code') && !editor.isActive('codeBlock'),
    command: ({ editor, range, props }: { editor: Editor, range: { from: number, to: number }, props: unknown }) => {
      const after = editor.state.selection.$to.nodeAfter?.text?.startsWith(' ')
      const is = sign === '@' ? { type: 'mention', attrs: { id: props } } : { type: 'text', text: `#${props}` }
      const to = { from: range.from, to: range.to + (after ? 1 : 0) }
      editor.chain().focus().insertContentAt(to, [is, { type: 'text', text: ' ' }]).run()
    },
    render: () => ({
      onStart: (props: SuggestionProps) => box.does.asks(asked(props)),
      onUpdate: (props: SuggestionProps) => box.does.asks(asked(props)),
      onExit: () => box.does.asks(null),
      onKeyDown: ({ event }: { event: KeyboardEvent }) => box.does.presses(event.key),
    }),
  }
}

/** Everything that the box can show. */
export const extensions = (box: Holder) => [
  StarterKit.configure({
    link: { openOnClick: false, markdownLinks: true, isAllowedUri: url => clickable(url ?? '') !== '', shouldAutoLink: url => clickable(url) !== '', HTMLAttributes: { target: null, rel: null } },
    underline: false, // Markdown has nothing for it
    dropcursor: false,
    gapcursor: false,
  }),
  Markdown,
  Mention.configure({
    renderText: ({ node }) => `@${node.attrs.id}`,
    renderHTML: ({ node }) => ['span', { class: node.attrs.id === 'human' ? 'tag me' : 'tag' }, `@${node.attrs.id}`],
    suggestions: [suggests(box, '@'), suggests(box, '#')],
  }),
  looks,
  keys(box),
]

/** Whose rules hold for what you type, and for what you paste. */
export const TYPING = ['looks']
export const PASTING = ['link']
