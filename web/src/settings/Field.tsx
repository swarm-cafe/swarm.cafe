import { useContext, useId, type KeyboardEvent, type ReactNode } from 'react'
import { sentence } from '../app/api'
import { Reason } from '../parts/Reason'
import { Select, type Option, type OptionGroup } from '../parts/Select'
import { covers, ThePage, useDraft, type Ended } from './saves'

const LATER = <small className="later">Applies from the next start</small>

interface SectionProps {
  title?: string
  /** the setting that its rows are from. When some of them are gone, that is said here */
  at?: string
  /** what stands beside the title */
  action?: ReactNode
  children: ReactNode
}

export function Section({ title, at, action, children }: SectionProps) {
  const id = useId()
  const { file } = useContext(ThePage)
  return (
    <section aria-labelledby={title && id}>
      {title && <div className="head"><h2 id={id}>{title}</h2>{at !== undefined && file?.later.includes(at) && LATER}{action}</div>}
      <div className="lines">{children}</div>
    </section>
  )
}

/** What hardly anybody needs. */
export function More({ children }: { children: ReactNode }) {
  return <details className="more"><summary>More</summary>{children}</details>
}

interface RowProps {
  /** the setting, as the server names it. Mistakes in it are said here */
  at?: string
  /** parts of the setting that have rows of their own now */
  except?: string[]
  title: ReactNode
  about?: ReactNode
  picture?: ReactNode
  /** it only applies from the next start, which its file doesn't say */
  later?: boolean
  /** what is wrong with it, which its file doesn't say */
  why?: string | null
  children?: ReactNode
  /** what stands below it */
  below?: ReactNode
}

/** One setting: what it is, and the field for it. */
export function Row({ at, except = [], title, about, picture, later = false, why = null, children, below }: RowProps) {
  const { file, refused } = useContext(ThePage)
  const mine = (place: string) => at !== undefined && covers(at, place) && !except.some(one => covers(`${at}.${one}`, place))
  const wrong = at !== undefined && refused?.at === at ? refused.why : why ?? file?.wrong.find(one => mine(one.at))?.why
  return (
    <div className="row" data-at={at}>
      <div className="line">
        {picture}
        <div className="what"><b>{title}</b>{about && <small>{about}</small>}{(later || file?.later.some(mine)) && LATER}</div>
        {children && <div className="controls">{children}</div>}
      </div>
      {wrong && <p className="refused" role="alert"><Reason text={sentence(wrong)} /></p>}
      {below}
    </div>
  )
}

interface TextProps {
  label: string
  value: string | null
  placeholder?: string
  /** `number`: a short one. `lines`: with several lines, and Enter begins another one */
  kind?: 'text' | 'number' | 'lines'
  /** null: it's empty now */
  onSave: (value: string | null) => Promise<Ended>
}

/** Saved when you leave it, or with Enter. Escape takes back what you typed. */
export function Text({ label, value, placeholder, kind = 'text', onSave }: TextProps) {
  const { forget } = useContext(ThePage)
  const draft = useDraft(value ?? '', its => onSave(!its.trim() ? null : kind === 'lines' ? its : its.trim()), true)
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Enter' && kind !== 'lines' && !event.repeat) draft.save(undefined, true)
    if (event.key === 'Escape') { draft.leave(); forget() }
  }
  const its = { 'aria-label': label, value: draft.shown, placeholder, onKeyDown, onBlur: () => draft.save(), spellCheck: false, autoComplete: 'off' }
  return kind === 'lines'
    ? <textarea {...its} rows={2} onChange={event => draft.type(event.target.value)} />
    : <input {...its} className={kind === 'number' ? 'number' : undefined} inputMode={kind === 'number' ? 'numeric' : undefined} autoCapitalize="off" onChange={event => draft.type(event.target.value)} />
}

/** What the swarm refuses stays text, so that it says why. */
export function Count({ onSave, unit, value, ...more }: { label: string, value: number | null, unit?: string, onSave: (value: number | string | null) => Promise<Ended> }) {
  return <><Text {...more} kind="number" value={value === null ? null : `${value}`} onSave={text => onSave(text !== null && /^\s*\d{1,15}\s*$/.test(text) ? Number(text) : text)} />{unit && <span className="unit">{unit}</span>}</>
}

/** One entry in each line. */
export function Lines({ value, onSave, ...more }: { label: string, value: string[], placeholder?: string, onSave: (value: string[]) => Promise<Ended> }) {
  return <Text {...more} kind="lines" value={value.join('\n')} onSave={text => onSave((text ?? '').split('\n').map(line => line.trim()).filter(Boolean))} />
}

interface ChoiceProps {
  label: string
  options: (Option | OptionGroup)[]
  value: string | null
  hint?: string
  onSave: (value: string) => Promise<Ended>
}

export function Choice({ onSave, value, ...more }: ChoiceProps) {
  const draft = useDraft(value, its => onSave(its!))
  return <Select {...more} value={draft.shown} onChange={its => draft.save(its, true)} />
}

export function Toggle({ label, value, onSave }: { label: string, value: boolean, onSave: (value: boolean) => Promise<Ended> }) {
  const draft = useDraft(value, onSave)
  return <button type="button" role="switch" className="toggle" aria-label={label} aria-checked={draft.shown} onClick={() => draft.save(!draft.shown, true)} />
}

/** Any number of these. */
export function Several({ label, options, value, onSave }: { label: string, options: string[], value: string[], onSave: (value: string[]) => Promise<Ended> }) {
  const draft = useDraft(value, onSave)
  const all = [...options, ...draft.shown.filter(one => !options.includes(one))]
  return (
    <div className="several" role="group" aria-label={label}>
      {all.map(one => {
        const chosen = draft.shown.includes(one)
        return <button key={one} type="button" aria-pressed={chosen} onClick={() => draft.save(chosen ? draft.shown.filter(other => other !== one) : [...draft.shown, one], true)}>{one}</button>
      })}
    </div>
  )
}
