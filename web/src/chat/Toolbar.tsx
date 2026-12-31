import { useEditorState, type Editor } from '@tiptap/react'
import { useState, type ReactNode } from 'react'
import { Icon } from '../parts/Icon'
import { clickable } from './text'
import './MessageBox.css'

/** The formatting, as in Slack. */
export function Toolbar({ editor }: { editor: Editor }) {
  const [address, setAddress] = useState<string | null>(null)
  const on = useEditorState({
    editor,
    selector: ({ editor }) => Object.fromEntries(
      ['bold', 'italic', 'strike', 'link', 'orderedList', 'bulletList', 'blockquote', 'code', 'codeBlock'].map(name => [name, editor.isActive(name)])),
  })
  const does = () => editor.chain().focus()
  const button = (name: string, title: string, does: () => void, shown: ReactNode) => (
    <button type="button" title={title} aria-label={title} aria-pressed={on[name]}
      onMouseDown={event => event.preventDefault()} onClick={does}>{shown}</button> // the box keeps the focus and what is selected
  )
  const link = () => {
    if (on.link) does().extendMarkRange('link').unsetLink().run()
    else setAddress(address === null ? '' : null)
  }
  const takeAddress = () => {
    const href = address!.trim()
    if (!clickable(href)) return
    if (editor.state.selection.empty) does().insertContent({ type: 'text', text: href, marks: [{ type: 'link', attrs: { href } }] }).run()
    else does().setLink({ href }).run()
    setAddress(null)
  }
  return (
    <>
      <div className="toolbar" role="toolbar" aria-label="Formatting">
        {button('bold', 'Bold', () => does().toggleBold().run(), <b>B</b>)}
        {button('italic', 'Italic', () => does().toggleItalic().run(), <i>I</i>)}
        {button('strike', 'Strikethrough', () => does().toggleStrike().run(), <s>S</s>)}
        <span className="line" />
        {button('link', 'Link', link, <Icon name="link" />)}
        {button('orderedList', 'Numbered list', () => does().toggleOrderedList().run(), <Icon name="numbers" />)}
        {button('bulletList', 'List', () => does().toggleBulletList().run(), <Icon name="list" />)}
        {button('blockquote', 'Quote', () => does().toggleBlockquote().run(), <Icon name="quote" />)}
        <span className="line" />
        {button('code', 'Code', () => does().toggleCode().run(), <Icon name="code" />)}
        {button('codeBlock', 'Block of code', () => does().toggleCodeBlock().run(), <Icon name="block" />)}
      </div>
      {address !== null && (
        <div className="address">
          <input autoFocus aria-label="Address of the link" placeholder="https://" value={address} onChange={event => setAddress(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter') { event.preventDefault(); takeAddress() }
              if (event.key === 'Escape') { setAddress(null); editor.commands.focus() }
            }} />
          <button type="button" disabled={!clickable(address.trim())} onClick={takeAddress}>Add</button>
        </div>
      )}
    </>
  )
}
