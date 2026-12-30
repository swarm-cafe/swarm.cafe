import { Fragment, Slice } from '@tiptap/pm/model'
import { EditorContent, useEditor, useEditorState, type Editor } from '@tiptap/react'
import { useCallback, useEffect, useId, useLayoutEffect, useState } from 'react'
import { reason, Refused, suggestions } from '../app/api'
import type { MessageShown, PlaceGiven, PostGiven, TicketSuggested } from '../data'
import { Icon } from '../parts/Icon'
import { draft, keep, keyOf, onItsWay, sends } from './drafts'
import { EmojiPicker } from './EmojiPicker'
import { extensions, PASTING, TYPING, Holder, type Asked } from './keys'
import './Markdown.css'
import { plain, shown, written } from './markdown'
import './MessageBox.css'
import { isAsked, suggested, type Known, type Suggested } from './suggest'
import { Suggestions } from './Suggestions'
import { Toolbar } from './Toolbar'

const UNKNOWN = 'The swarm doesn\'t answer, so maybe this wasn\'t sent. Send it again. It\'s never there twice.'

interface Props {
  /** null in #help */
  project: string | null
  place: PlaceGiven
  /** what stands in the empty box */
  hint: string
  known: Known
  /** what to know before you write */
  note?: string | null
  /** your message that is corrected here */
  corrects?: MessageShown | null
  onLeave?: () => void
  /** Ends once it's saved, and fails with the reason. */
  onSend: (given: PostGiven) => Promise<unknown>
}

/** Another `place`, or another message that is corrected, needs another `key`. */
export function MessageBox({ project, place, hint, known, note = null, corrects = null, onLeave, onSend }: Props) {
  const key = keyOf(project, place, corrects?.id)
  const [why, setWhy] = useState<string | null>(() => draft(key)?.why ?? null)
  const [sending, setSending] = useState(false)
  const [picking, setPicking] = useState(false)
  const [asked, setAsked] = useState<Asked | null>(null)
  const [selected, setSelected] = useState<number | null>(null) // null: the first one, until you move
  const list = useId()
  const [box] = useState(() => new Holder())
  const [all] = useState(() => extensions(box))
  const editor = useEditor({
    extensions: all,
    injectCSS: false, // the website allows no such styles. They are in base.css
    enableInputRules: TYPING,
    enablePasteRules: PASTING,
    autofocus: 'end',
    editorProps: {
      attributes: { 'class': 'md', 'role': 'textbox', 'aria-multiline': 'true', 'aria-label': hint },
      handlePaste: (_, event) => pastes(event),
    },
    onCreate: ({ editor }) => {
      const before = draft(key)?.doc ?? (corrects && shown(corrects.text, text => editor.markdown!.parse(text)))
      if (before) editor.commands.setContent(before, { emitUpdate: false })
      if (before) editor.commands.focus('end')
      const its = onItsWay(key) // you left the page meanwhile
      if (its) waitsFor(its, editor)
    },
    onUpdate: ({ editor }) => {
      const doc = editor.getJSON()
      keep(key, written(doc) ? { ...draft(key), doc } : null)
    },
  })
  const { empty } = useEditorState({ editor, selector: ({ editor }) => ({ empty: editor.isEmpty }) })

  const tickets = useTickets(project, asked)
  const fitting = asked ? suggested(asked, known, tickets) : []
  const at = Math.min(selected ?? 0, fitting.length - 1)
  const take = (one: Suggested) => asked!.insert(one.text)

  /** Text is read as Markdown. What a browser copies has its own formatting. */
  const pastes = (event: ClipboardEvent): boolean => {
    const text = event.clipboardData?.getData('text/plain')
    if (!text || event.clipboardData!.getData('text/html') || editor.isActive('codeBlock')) return false
    const lines = text.replace(/\r\n?/g, '\n')
    const content = shown(lines, text => editor.markdown!.parse(text)).content!
    const texts = content.every(({ type }) => type === 'paragraph')
    if (texts && content.length === 1) return editor.commands.insertContent(content[0]!.content ?? [])
    const { $from, $to } = editor.state.selection
    if ($from.parentOffset === 0 && $to.parentOffset === $to.parent.content.size) return editor.commands.insertContent(content)
    // within a line, its first and last lines go on with what is there. A list or a block of code couldn't do that
    const nodes = (texts ? content : plain(lines).content!).map(one => editor.schema.nodeFromJSON(one))
    editor.view.dispatch(editor.state.tr.replaceSelection(new Slice(Fragment.from(nodes), 1, 1)).scrollIntoView())
    return true
  }

  const send = () => {
    const doc = editor.getJSON(), text = written(doc)
    if (!text || sending) return
    const tried = draft(key)?.tried
    const id = tried?.text === text ? tried.id : crypto.randomUUID()
    keep(key, { doc, tried: { id, text } })
    const its = onSend({ project, place, text, id, replaces: corrects?.id ?? null })
    sends(key, its)
    waitsFor(its, editor)
  }

  const waitsFor = (its: Promise<unknown>, editor: Editor) => {
    const wasIn = editor.isFocused
    editor.setEditable(false, false) // what is typed meanwhile would be gone with the rest
    setSending(true)
    setWhy(null)
    its.then(() => {
      keep(key, null)
      if (!editor.isDestroyed) editor.commands.clearContent()
      if (corrects) onLeave?.()
    }, (error: unknown) => {
      const why = error instanceof Refused ? reason(error) : UNKNOWN
      const its = draft(key)
      if (its) keep(key, { ...its, why }) // this box can be gone, and the next one says it
      setWhy(why)
    }).finally(() => {
      setSending(false)
      if (editor.isDestroyed) return
      editor.setEditable(true, false)
      if (wasIn) editor.commands.focus()
    })
  }

  const asks = useCallback((now: Asked | null) => { setAsked(now); setSelected(null) }, [])
  useLayoutEffect(() => {
    const moves = (by: number) => setSelected((at + by + fitting.length) % fitting.length)
    box.becomes({
      send,
      asks,
      takes: () => {
        const one = fitting[at]
        const there = ({ text }: Suggested) => text === asked!.typed
        if (!one || (selected === null ? fitting.some(there) : there(one))) return false
        take(one)
        return true
      },
      presses: key => {
        if (fitting.length === 0) return false
        if (key === 'ArrowDown') moves(1)
        else if (key === 'ArrowUp') moves(-1)
        else if (key === 'Tab') take(fitting[at]!)
        else return false
        return true
      },
    })
  })
  useEffect(() => {
    const { dom } = editor.view
    if (fitting.length > 0) dom.setAttribute('aria-activedescendant', `${list}-${at}`)
    else dom.removeAttribute('aria-activedescendant')
  }, [editor, list, at, fitting.length])

  return (
    <div className="message-box">
      {note && <p className="before">{note}</p>}
      {corrects && <p className="before">You're correcting your message. <button type="button" onClick={onLeave}>Cancel</button></p>}
      <div className={`box ${empty ? 'empty' : ''}`}>
        {fitting.length > 0 && <Suggestions id={list} all={fitting} selected={at} onTake={take} />}
        <Toolbar editor={editor} />
        <EditorContent editor={editor} className="writing" />
        <div className="below">
          <button type="button" title="Emoji" aria-label="Emoji" onClick={() => setPicking(true)}><Icon name="react" /></button>
          {picking && <div className="picking"><EmojiPicker onClose={() => setPicking(false)}
            onPick={emoji => { setPicking(false); editor.chain().focus().insertContent({ type: 'text', text: emoji }).run() }} /></div>}
          <button type="button" className="send" title="Send" aria-label="Send" disabled={empty || sending} onClick={send}><Icon name="send" /></button>
        </div>
      </div>
      {why && <p className="refused" role="alert">{why}</p>}
    </div>
  )
}

/** Those that fit what is typed after a `#`. */
function useTickets(project: string | null, asked: Asked | null): TicketSuggested[] {
  const [found, setFound] = useState<{ typed: string, tickets: TicketSuggested[] } | null>(null)
  const typed = asked?.sign === '#' && isAsked(asked) ? asked.typed : null
  useEffect(() => {
    if (project === null || typed === null) return
    const stop = new AbortController()
    suggestions(project, typed, stop.signal).then(({ tickets }) => setFound({ typed, tickets }), () => {}) // nothing is suggested then
    return () => stop.abort()
  }, [project, typed])
  return typed !== null && found?.typed === typed ? found.tickets : []
}
