// What a page of the settings sends, and what became of it.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { reason, Refused, set as send } from '../app/api'
import type { SettingsFile, SettingsPage, SettingValue } from '../data'

/** Where a setting is in its file. */
export type Way = (string | number)[]
/** `same`: it was so already. `changed`: somebody else has changed the file, and the page shows that now */
export type Ended = 'saved' | 'same' | 'changed' | 'refused'

export interface Saves {
  file: SettingsFile | null
  refused: { at: string, why: string } | null
  /** One setting. Null takes it out of the file, so it has its default. `adds`: it's one more in a list, at its end */
  set: (path: Way, value: SettingValue, adds?: 'adds') => Promise<Ended>
  /** Something else that the page asks for. `at`: where it's said when that is refused */
  does: (at: string, asks: () => Promise<unknown>) => Promise<Ended>
  /** You leave what was refused. */
  forget: () => void
  /** You've added something to a list or taken it out, and the page doesn't show the new numbers yet. */
  renumbers: boolean
}

export const ThePage = createContext<Saves>({ file: null, refused: null, set: async () => 'saved', does: async () => 'saved', forget: () => {}, renumbers: false })

/** As the server names it. */
export const nameOf = (path: Way): string => path.map(one => typeof one === 'number' ? `[${one}]` : `.${one}`).join('').replace(/^\./, '')
/** Whether this place is there, or within it. */
export const covers = (at: string, place: string): boolean => place === at || place.startsWith(`${at}.`) || place.startsWith(`${at}[`)

const CHANGED = 'The file was changed meanwhile'

/** Each change is sent once the one before it was answered, since it says which content of the file it's for. */
export function useSaves({ project, file }: SettingsPage, shown: RefObject<HTMLElement | null>): Saves {
  const [refused, setRefused] = useState<Saves['refused']>(null)
  const seen = useRef(file?.seen ?? '')
  const before = useRef<Promise<unknown>>(Promise.resolve())
  const now = file?.seen
  /** The contents of the file in which each number still means the same as in `seen`. */
  const steady = useRef<ReadonlySet<string>>(new Set([now ?? '']))
  const [renumbering, setRenumbering] = useState(0)
  /** The contents from before the last change of the numbers, until the page shows another one. */
  const [old, setOld] = useState<ReadonlySet<string>>(new Set())
  if (old.size > 0 && now !== undefined && !old.has(now)) setOld(new Set())
  useEffect(() => {
    if (now === undefined) return
    seen.current = now
    if (!steady.current.has(now)) steady.current = new Set([now])
  }, [now])

  const does = useCallback((at: string, asks: () => Promise<unknown>) => {
    const its = before.current.then(async (): Promise<Ended> => {
      try {
        await asks()
        setRefused(null)
        return 'saved'
      } catch (error) {
        const field = error instanceof Refused ? error.field : null
        setRefused({ at: field === null ? at : placed(shown.current, field) ?? at, why: reason(error) })
        return error instanceof Refused && error.message.startsWith(CHANGED) ? 'changed' : 'refused'
      }
    })
    before.current = its
    return its
  }, [shown])
  const which = file?.file
  const set = useCallback(async (path: Way, value: SettingValue, adds?: 'adds') => {
    let same = false
    const changesNumbers = adds !== undefined || value === null && typeof path.at(-1) === 'number'
    if (changesNumbers) setRenumbering(number => number + 1)
    const ended = await does(nameOf(path), async () => {
      const known = steady.current
      // you meant what had this number on the page then
      if (path.some(one => typeof one === 'number') && !known.has(now!)) throw new Refused(`${CHANGED}. This is how it is now`, null, 409)
      const was = seen.current
      const answer = await send({ file: which!, project, path, value, seen: was })
      same = answer.seen === was
      seen.current = answer.seen
      steady.current = changesNumbers ? new Set([answer.seen]) : new Set([...known, answer.seen])
      // a change can also bring an earlier content back, whose numbers are right again
      setOld(old => new Set([...changesNumbers ? known : old].filter(one => one !== answer.seen)))
    })
    if (changesNumbers) setRenumbering(number => number - 1)
    return ended === 'saved' && same ? 'same' : ended
  }, [does, project, which, now])
  const forget = useCallback(() => setRefused(null), [])
  const renumbers = renumbering > 0 || now !== undefined && old.has(now)
  return useMemo(() => ({ file, refused, set, does, forget, renumbers }), [file, refused, set, does, forget, renumbers])
}

/** The closest place on the page that this field is in. The mistake can be at another setting than the one you changed. */
function placed(shown: HTMLElement | null, field: string): string | null {
  const places = [...shown?.querySelectorAll<HTMLElement>('[data-at]') ?? []].map(one => one.dataset.at!)
  return places.filter(at => covers(at, field)).sort((one, other) => other.length - one.length)[0] ?? null
}

const same = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other)

export interface Draft<T> {
  shown: T
  type: (value: T) => void
  /** `again`: also when it was refused just now */
  save: (value?: T, again?: boolean) => void
  leave: () => void
}

/** What you've typed or selected, until the page has it. `stays`: also when it was refused, so you can correct it. */
export function useDraft<T>(value: T, saves: (value: T) => Promise<Ended>, stays = false): Draft<T> {
  const [draft, setDraft] = useState<{ its: T } | null>(null)
  const [sent, setSent] = useState<{ its: T } | null>(null)
  const { file } = useContext(ThePage)
  const now = { value, seen: file?.seen }
  const [was, setWas] = useState(now)
  if (!same(was, now)) { // the file is another one, also when this setting still has the same value
    setWas(now)
    const typesOn = draft !== null && (sent === null ? same(was.value, value) : !same(draft.its, sent.its))
    if (!typesOn) setDraft(null)
    setSent(null)
  }
  const save = (its = draft === null ? value : draft.its, again = false) => {
    if (sent === null ? same(its, value) : !again && same(its, sent.its)) {
      if (sent === null) setDraft(null)
      return
    }
    setDraft({ its })
    setSent({ its })
    void saves(its).then(ended => {
      if (ended === 'saved' || ended === 'refused' && stays) return
      setDraft(now => now !== null && same(now.its, its) ? null : now)
      setSent(null)
    })
  }
  return { shown: draft === null ? value : draft.its, type: its => setDraft({ its }), save, leave: () => { setDraft(null); setSent(null) } }
}
