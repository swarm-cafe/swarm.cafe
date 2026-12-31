import { Avatar } from '../parts/Avatar'
import type { Suggested } from './suggest'
import './MessageBox.css'

interface Props {
  id: string
  all: Suggested[]
  /** the one that Enter takes */
  selected: number
  onTake: (one: Suggested) => void
}

/** What fits what is typed after a `@` or a `#`. */
export function Suggestions({ id, all, selected, onTake }: Props) {
  return (
    <div className="suggestions" id={id} role="listbox" aria-label="Suggestions">
      {all.map((one, at) => (
        <div key={`${one.kind} ${one.text}`} id={`${id}-${at}`} role="option" aria-selected={at === selected}
          onMouseDown={event => { event.preventDefault(); onTake(one) }}>{/* the box keeps the focus */}
          <Shown one={one} />
        </div>
      ))}
    </div>
  )
}

function Shown({ one }: { one: Suggested }) {
  switch (one.kind) {
    case 'employee': return <><Avatar name={one.name} size="small" /><b>{one.name}</b><small>@{one.text}</small></>
    case 'channel': return <><span className="sign">#</span><b>{one.text}</b></>
    case 'ticket': return <><span className="number">#{one.text}</span><span className="what">{one.title}</span></>
  }
}
