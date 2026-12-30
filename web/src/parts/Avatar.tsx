import { createContext, useContext } from 'react'
import './Avatar.css'

const COLOURS = 8
/** your own name in the chat */
export const YOU = 'human'

/** What a small picture has of the name. */
export function short(name: string): string {
  if (name === YOU) return 'You'
  const words = name.split(/[\s_-]+/).filter(Boolean)
  const first = words[0] ?? '?'
  if (/^\p{Lu}{2,3}$/u.test(first)) return first // such as QA
  return words.slice(0, 2).map(word => [...word][0]!.toUpperCase()).join('')
}

/** The names of a project's employees, in the order of its settings, for all pictures within it. */
export const Team = createContext<string[]>([])

const own = (name: string) => [...name].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)!) % 9973, 7) % COLOURS

/** The one that comes from the name, or the next one that nobody before it in the team has. So whoever joins the team as
 * its last one changes no other colour. */
function colourOf(name: string, team: string[]): number {
  const taken = new Set<number>()
  for (const one of team) {
    let its = own(one)
    while (taken.has(its) && taken.size < COLOURS) its = (its + 1) % COLOURS
    if (one === name) return its
    taken.add(its)
  }
  return own(name)
}

/** Of an employee, of you, or of a project. The same name always has the same colour. */
export function Avatar({ name, size = 'large' }: { name: string, size?: 'huge' | 'large' | 'medium' | 'small' }) {
  const colour = colourOf(name, useContext(Team))
  return <span className={`avatar ${size} ${name === YOU ? 'you' : `colour-${colour}`}`} aria-hidden="true">{short(name)}</span>
}
