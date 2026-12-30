import { useState } from 'react'
import type { ActivityPage } from '../data'
import '../frame/Frame.css'
import { Switch } from '../parts/Switch'
import './Activity.css'
import { Item } from './Item'

const MORE = 100 // so many more items at a time

interface Props {
  page: ActivityPage
  /** there is more than one project */
  several: boolean
  /** So many items should be there. */
  onMore: (count: number) => void
}

/** Everything that is for you, as in Slack. What is opened is beside it. */
export function Activity({ page: { items, more, opened }, several, onMore }: Props) {
  const [only, setOnly] = useState<'all' | 'yours'>('all')
  const yours = items.filter(one => one.waits_for_you)
  const shown = only === 'all' ? items : yours
  return (
    <>
      <header className="pane-head activity-head">
        <div className="title">Activity</div>
        <Switch value={only} onChange={setOnly}
          options={[{ value: 'all', label: 'All' }, { value: 'yours', label: yours.length > 0 ? `Waits for you ${yours.length}` : 'Waits for you' }]} />
      </header>
      <div className="activity">
        {shown.map(item => <Item key={item.id} item={item} opened={item.id === opened} several={several} />)}
        {shown.length === 0 && <p className="nothing">{only === 'yours' ? 'Nothing waits for you.' : 'There is nothing for you yet. Messages that tag you, answers to yours and what your tickets need come here.'}</p>}
        {more && only === 'all' && <button type="button" className="more" onClick={() => onMore(items.length + MORE)}>Show older ones</button>}
      </div>
    </>
  )
}

/** Beside the list, while nothing is opened. A narrow window has no room for it. */
export function NothingOpened() {
  return <aside className="nothing-opened">Choose something on the left to read and answer it here.</aside>
}
