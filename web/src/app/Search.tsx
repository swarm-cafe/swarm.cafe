import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { nameOf } from '../chat/Message'
import { when } from '../chat/time'
import type { Hit, Hits } from '../data'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import { Switch } from '../parts/Switch'
import { reason, search } from './api'
import { go } from './browser'
import { useDismiss } from './dismiss'
import './Search.css'

const PAUSE = 150 // milliseconds after a key until it's searched

interface Props {
  /** the selected one */
  project: string | null
  /** there are others too */
  several: boolean
}

/** What was found, or why it failed, and for what. */
type Found = { words: string, project: string | null } & ({ hits: Hits } | { why: string })

/** Finds messages and tickets, at the top of every page. Ctrl+K leads here. */
export function Search({ project, several }: Props) {
  const [open, setOpen] = useState(false)
  const [words, setWords] = useState('')
  const [everywhere, setEverywhere] = useState(false)
  const [selected, setSelected] = useState(0)
  const all = useRef<HTMLDivElement>(null), field = useRef<HTMLInputElement>(null), list = useId()
  const close = useCallback(() => { setOpen(false); field.current?.blur() }, [])
  useDismiss(all, open, close)
  useEffect(() => {
    const key = (event: globalThis.KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'k' || !(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey) return
      event.preventDefault() // some browsers have a search of their own there
      field.current?.focus()
      field.current?.select()
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [])

  const scope = everywhere ? null : project
  const found = useFound(open ? words.trim() : '', scope)
  const hits = found && 'hits' in found ? found.hits.found : []
  const at = Math.max(Math.min(selected, hits.length - 1), 0) // also while there are none
  useEffect(() => { all.current?.querySelector('[aria-selected=true]')?.scrollIntoView?.({ block: 'nearest' }) }, [at])

  const keys = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Enter' && hits[at]) {
      if (found?.words !== words.trim() || found.project !== scope) return // the answer to what you typed isn't there yet
      close()
      go(hits[at].opens)
    } else if (event.key === 'ArrowDown') setSelected(Math.max(Math.min(at + 1, hits.length - 1), 0))
    else if (event.key === 'ArrowUp') setSelected(Math.max(at - 1, 0))
    else return
    event.preventDefault()
  }
  return (
    <div className={`search ${open ? 'open' : ''}`} role="search" ref={all}>
      <label>
        <Icon name="search" />
        <input ref={field} type="text" role="combobox" aria-label="Search" aria-expanded={open && hits.length > 0} aria-controls={list} aria-activedescendant={hits[at] && `${list}-${at}`}
          placeholder={`Search ${project ?? '#help'}`} value={words} autoComplete="off" spellCheck={false} onFocus={() => setOpen(true)} onKeyDown={keys}
          onChange={event => { setWords(event.target.value); setSelected(0); setOpen(true) }} />
        <kbd>Ctrl K</kbd>
      </label>
      {open && (
        <div className="results">
          {project !== null && several && (
            <Switch value={everywhere ? 'all' : 'one'} onChange={value => { setEverywhere(value === 'all'); setSelected(0); field.current?.focus() }}
              options={[{ value: 'one', label: project }, { value: 'all', label: 'All projects' }]} />
          )}
          {found === null ? <p>{words.trim() ? 'Searching…' : 'Finds messages and tickets, also in #help.'}</p>
            : 'why' in found ? <p role="alert">{found.why}</p> : <>
              {hits.length === 0 && <p>Nothing has all of these words.</p>}
              <div id={list} role="listbox" aria-label="Results">
                {hits.map((hit, n) => (
                  <a key={hit.opens} id={`${list}-${n}`} role="option" aria-selected={n === at} tabIndex={-1} href={hit.opens} onClick={close}>
                    <Shown hit={hit} several={several} />
                  </a>
                ))}
              </div>
              {found.hits.left_out.length > 0 && <p>Can't be searched now: {found.hits.left_out.join(', ')}</p>}
            </>}
        </div>
      )}
    </div>
  )
}

function Shown({ hit: { project, kind, title, who, text, at }, several }: { hit: Hit, several: boolean }) {
  return (
    <>
      {who === null ? <span className="sign"><Icon name="board" /></span> : <Avatar name={who} size="medium" />}
      <span className="content">
        <span className="head">
          <b>{kind === 'ticket' || who === null ? title : nameOf(who)}</b>
          <small>{[several && project, kind === 'message' && title, when(at)].filter(Boolean).join(' · ')}</small>
        </span>
        <span className="text">{text}</span>
      </span>
    </>
  )
}

/** The last answer stays until the next one is there. Null: there is none yet, or nothing is searched. */
function useFound(words: string, project: string | null): Found | null {
  const [found, setFound] = useState<Found | null>(null)
  useEffect(() => {
    if (!words) return
    const stop = new AbortController()
    const later = setTimeout(() => {
      search(words, project, stop.signal).then(
        hits => { if (!stop.signal.aborted) setFound({ words, project, hits }) },
        (error: unknown) => { if (!stop.signal.aborted) setFound({ words, project, why: `${reason(error)}.`.replace(/\.\.$/, '.') }) })
    }, PAUSE)
    return () => {
      clearTimeout(later)
      stop.abort()
    }
  }, [words, project])
  return words ? found : null
}
