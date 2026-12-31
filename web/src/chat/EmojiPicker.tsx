import { useRef, useState } from 'react'
import { useDismiss } from '../app/dismiss'
import { emojiIn, KNOWN, OTHERS } from './emoji'
import './EmojiPicker.css'

/** Any emoji: from the list, or typed into the field. */
export function EmojiPicker({ onPick, onClose }: { onPick: (emoji: string) => void, onClose: () => void }) {
  const [search, setSearch] = useState('')
  const all = useRef<HTMLDivElement>(null)
  useDismiss(all, true, onClose)
  const typed = emojiIn(search)
  const word = search.toLowerCase().replace(/[:_]/g, ' ').trim()
  const known = typed ? [[typed, typed] as const] : KNOWN.filter(([name]) => name.includes(word))
  const button = (name: string, emoji: string) => (
    <button key={emoji} type="button" title={name} aria-label={name} onClick={() => onPick(emoji)}>{emoji}</button>
  )
  return (
    <div className="emoji-picker" ref={all}>
      <input autoFocus placeholder="Search emoji" value={search} onChange={event => setSearch(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && word && known[0]) onPick(known[0][1]) }} />
      <div className="all">
        {known.map(([name, emoji]) => button(name, emoji))}
        {!word && OTHERS.map(emoji => button(emoji, emoji))}
      </div>
      {known.length === 0 && <p>No emoji with this name. You can also paste one.</p>}
    </div>
  )
}
