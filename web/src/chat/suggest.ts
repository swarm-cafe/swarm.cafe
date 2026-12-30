import type { EmployeeInSidebar, TicketSuggested } from '../data'
import type { Asked } from './keys'
import { folded } from './text'

const MOST = 8

/** `text`: what stands after the sign once it's taken. */
export type Suggested = { text: string } & (
  | { kind: 'employee', name: string }
  | { kind: 'channel' }
  | { kind: 'ticket', title: string }
)

/** Who and what can be meant. */
export interface Known { employees: Pick<EmployeeInSidebar, 'name' | 'tag'>[], channels: string[] }

/** A `#` alone, or with a space after it, begins a heading. */
export const isAsked = ({ sign, typed }: Asked) => sign === '@' || /^[\p{L}\p{N}]/u.test(typed)

/** What fits what was typed, the best first. */
export function suggested(asked: Asked, { employees, channels }: Known, tickets: TicketSuggested[]): Suggested[] {
  if (!isAsked(asked)) return []
  const typed = folded(asked.typed)
  const fits = (name: string) => name.startsWith(typed) ? 2 : name.split('-').some(part => part.startsWith(typed)) ? 1 : 0
  const best = <T>(all: T[], name: (one: T) => string) =>
    all.filter(one => fits(name(one)) > 0).sort((one, other) => fits(name(other)) - fits(name(one)))
  const found: Suggested[] = asked.sign === '@'
    ? best(employees, ({ tag }) => tag).map(({ name, tag }) => ({ kind: 'employee', text: tag, name }))
    : [
        ...best(channels, name => name).map(text => ({ kind: 'channel' as const, text })),
        ...tickets.map(({ id, title }) => ({ kind: 'ticket' as const, text: String(id), title })),
      ]
  return found.slice(0, MOST)
}
