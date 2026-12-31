import { useEffect, useRef, useState } from 'react'
import { add, addRepository, branches, reason, Refused } from '../app/api'
import type { BranchesFound } from '../data'
import { Button } from '../parts/Button'
import { Reason } from '../parts/Reason'
import { Icon } from '../parts/Icon'
import { Select } from '../parts/Select'
import './Projects.css'

interface Repository {
  id: number
  address: string
  looking: boolean
  /** null: nobody has looked at this address yet, or it can't be used */
  found: BranchesFound | null
  branch: string | null
  why: string | null
}

const empty = (id: number): Repository => ({ id, address: '', looking: false, found: null, branch: null, why: null })

interface Props {
  /** gets the name of the project. Not once you've left the page */
  onAdded: (project: string) => void
}

export function Add({ onAdded }: Props) {
  return (
    <div className="adding">
      <div className="middle">
        <h1>Add a project</h1>
        <p className="about">The swarm works on its own copy, and merges into the branch that you select.</p>
        <Repositories onAdded={onAdded} />
      </div>
    </div>
  )
}

/** The ones that you want to add, with their branches. `to`: a project that is there. Without it, they're a new one. */
export function Repositories({ to, onAdded }: Props & { to?: string }) {
  const [all, setAll] = useState([empty(0)])
  const [name, setName] = useState('')
  const [adding, setAdding] = useState(false)
  const [refused, setRefused] = useState<{ why: string, field: string | null } | null>(null)
  const here = useRef(true)
  useEffect(() => {
    here.current = true
    return () => { here.current = false }
  }, [])

  const change = (id: number, its: Partial<Repository>) => {
    setAll(now => now.map(one => one.id === id ? { ...one, ...its } : one))
    setRefused(null)
  }
  const look = (id: number, address: string) => {
    if (!address.trim()) return
    // what comes for an address that was changed meanwhile is about nothing any more
    const ends = (its: Partial<Repository>) =>
      setAll(now => now.map(one => one.id === id && one.address === address && one.looking ? { ...one, ...its, looking: false } : one))
    change(id, { address, looking: true, found: null, branch: null, why: null })
    branches(address).then(found => ends({ found, branch: found.usual }), (error: unknown) => ends({ why: reason(error) }))
  }
  const given = all.filter(({ address }) => address.trim())
  const ready = given.length > 0 && given.every(({ branch }) => branch !== null)
  const send = () => {
    setAdding(true)
    setRefused(null)
    const at = location.pathname // which changes before the next page is there
    const repositories = given.map(({ address, branch }) => ({ address, branch: branch! }))
    const added = to === undefined ? add({ repositories, name: name.trim() || null }) : addRepository({ project: to, repositories })
    added.then(
      ({ project }) => { if (here.current && location.pathname === at) onAdded(project) },
      (error: unknown) => {
        setAdding(false)
        setRefused({ why: reason(error), field: error instanceof Refused ? error.field : null })
      })
  }

  return (
    <>
      <h2>{all.length === 1 ? 'Repository' : 'Repositories'}</h2>
      <div className="lines">
        {all.map(one => (
          <Line key={one.id} its={one} disabled={adding} onLook={address => look(one.id, address)}
            onChange={address => change(one.id, { ...empty(one.id), address })} onBranch={branch => change(one.id, { branch })}
            onLeave={all.length === 1 ? undefined : () => { setAll(all.filter(({ id }) => id !== one.id)); setRefused(null) }} />
        ))}
      </div>
      {refused?.field === 'address' && <p className="refused alone" role="alert"><Reason text={refused.why} /></p>}
      <button type="button" className="another" disabled={adding} onClick={() => setAll([...all, empty(Math.max(...all.map(({ id }) => id)) + 1)])}><Icon name="add" />Another repository</button>
      {to === undefined && <>
        <h2>Name</h2>
        <div className="lines"><div className="given">
          <input aria-label="Name" placeholder="Like the repository" value={name} disabled={adding} onChange={event => { setName(event.target.value); setRefused(null) }} />
        </div></div>
      </>}
      {refused?.field === 'name' && <p className="refused alone" role="alert"><Reason text={refused.why} /></p>}
      <div className="last">
        {adding && <span role="status">Trying whether it can be used…</span>}
        <Button kind="main" disabled={!ready || adding} onClick={send}>{to === undefined ? 'Add project' : given.length > 1 ? 'Add repositories' : 'Add repository'}</Button>
      </div>
      {refused && refused.field !== 'address' && refused.field !== 'name' && <p className="refused alone" role="alert"><Reason text={refused.why} /></p>}
    </>
  )
}

interface LineProps {
  its: Repository
  disabled: boolean
  onChange: (address: string) => void
  onLook: (address: string) => void
  onBranch: (branch: string) => void
  /** without it, it's the only one */
  onLeave?: () => void
}

function Line({ its: { address, looking, found, branch, why }, disabled, onChange, onLook, onBranch, onLeave }: LineProps) {
  const isNew = !looking && !found && !why
  return (
    <div>
      <div className="given">
        <Icon name="branch" />
        <input aria-label="Address" aria-invalid={why !== null} placeholder="https://github.com/you/bakery" value={address} disabled={disabled} spellCheck={false} autoCapitalize="off" autoComplete="off"
          onChange={event => (event.nativeEvent as InputEvent).inputType === 'insertFromPaste' ? onLook(event.target.value) : onChange(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !looking && !found) onLook(address) }}
          onBlur={() => { if (isNew) onLook(address) }} />
        {looking && <span className="looking" role="status">Looking for its branches…</span>}
        {found && <Select label="Branch" options={found.branches} value={branch} hint="Select a branch" disabled={disabled} onChange={onBranch} />}
        {onLeave && <button type="button" className="leave" aria-label="Remove" disabled={disabled} onClick={onLeave}>✕</button>}
      </div>
      {why && <p className="refused" role="alert"><Reason text={why} /></p>}
    </div>
  )
}
