// The addresses of all pages. They are read and written here and nowhere else.

export type Level = 'epics' | 'stories' | 'tasks'
export type Kind = 'epic' | 'story' | 'task'

export type Address =
  | { page: 'home' }
  /** `item`: the opened one, a message or `ticket-<n>`. `project`: that of the item, and null in #help */
  | { page: 'activity', project: string | null, item: string | null }
  /** `message`: is highlighted */
  | { page: 'channel', project: string, channel: string, thread: number | null, message: number | null }
  | { page: 'help', thread: number | null, message: number | null }
  | { page: 'board', project: string, level: Level, ticket: number | null, message: number | null }
  /** what became of adding it */
  | { page: 'import', project: string }
  /** finds the board of the ticket */
  | { page: 'ticket', project: string, ticket: number, message: number | null }
  /** `ticket`: whose way is marked */
  | { page: 'workflow', project: string, level: Kind, ticket: number | null }
  | { page: 'employee', project: string, name: string }
  /** `project`: null for a run of the assistant in #help */
  | { page: 'run', project: string | null, run: string }
  /** `project`: null for the settings of the whole swarm */
  | { page: 'settings', project: string | null, name: string }
  | { page: 'add' }

const LEVELS: readonly string[] = ['epics', 'stories', 'tasks'] satisfies Level[]
const KINDS: readonly string[] = ['epic', 'story', 'task'] satisfies Kind[]
/** the channel that belongs to no project. A project can have this name too */
export const HELP = 'help'
/** instead of a project in an address of Activity, for #help. No project can have this name */
const IN_HELP = '-'
export const ACTIVITY: Address = { page: 'activity', project: null, item: null }

/** What is at this address, which can end with a `?…`. Null: no page is there. */
export function parse(written: string): Address | null {
  const [path = '', query] = written.split('?', 2)
  let parts: string[]
  try {
    parts = path.split('/').slice(1).map(decodeURIComponent)
  } catch { // a % that encodes nothing
    return null
  }
  const named = (what: string) => number(new URLSearchParams(query).get(what) ?? undefined)
  const message = named('message')
  const [first = '', second, third, fourth, fifth] = parts
  if (parts.length === 1 && first === '') return { page: 'home' }
  if (parts.length === 1 && first === 'add') return { page: 'add' }
  if (parts.length === 1 && first === 'activity') return ACTIVITY
  if (parts.length === 3 && first === 'activity' && second && third && /^(ticket-)?[0-9]{1,15}$/.test(third)) return { page: 'activity', project: second === IN_HELP ? null : second, item: third }
  if (parts.length === 2 && first === 'runs' && second) return { page: 'run', project: null, run: second }
  if (parts.length === 2 && first === 'settings' && second) return { page: 'settings', project: null, name: second }
  if (parts.length === 4 && first === 'settings' && second === 'p' && third && fourth) return { page: 'settings', project: third, name: fourth }
  if (parts.length <= 2 && first === HELP) return numbered(second, thread => ({ page: 'help', thread, message }))
  if (parts.length === 3 && first === 'p' && second && third === 'import') return { page: 'import', project: second }
  if (first !== 'p' || !second || !fourth || parts.length > 5) return null
  const project = second
  if (third === 'channels') return numbered(fifth, thread => ({ page: 'channel', project, channel: fourth, thread, message }))
  if (third === 'board' && LEVELS.includes(fourth)) return numbered(fifth, ticket => ({ page: 'board', project, level: fourth as Level, ticket, message }))
  if (parts.length > 4) return null
  if (third === 'tickets') return numbered(fourth, ticket => ticket === null ? null : { page: 'ticket', project, ticket, message })
  if (third === 'workflow' && KINDS.includes(fourth)) return { page: 'workflow', project, level: fourth as Kind, ticket: named('ticket') }
  if (third === 'employees') return { page: 'employee', project, name: fourth }
  if (third === 'runs') return { page: 'run', project, run: fourth }
  return null
}

/** Names in it are encoded, so `parse` finds them again. */
export function path(address: Address): string {
  switch (address.page) {
    case 'home': return '/'
    case 'activity': return address.item === null ? '/activity' : joined('activity', address.project ?? IN_HELP, address.item)
    case 'add': return '/add'
    case 'help': return joined(HELP, address.thread) + highlighted(address.message)
    case 'channel': return joined('p', address.project, 'channels', address.channel, address.thread) + highlighted(address.message)
    case 'board': return joined('p', address.project, 'board', address.level, address.ticket) + highlighted(address.message)
    case 'import': return joined('p', address.project, 'import')
    case 'ticket': return joined('p', address.project, 'tickets', address.ticket) + highlighted(address.message)
    case 'workflow': return joined('p', address.project, 'workflow', address.level) + (address.ticket === null ? '' : `?ticket=${address.ticket}`)
    case 'employee': return joined('p', address.project, 'employees', address.name)
    case 'run': return address.project === null ? joined('runs', address.run) : joined('p', address.project, 'runs', address.run)
    case 'settings': return address.project === null ? joined('settings', address.name) : joined('settings', 'p', address.project, address.name)
  }
}

/** A channel or a thread of it. `project`: null for #help. */
export function chat(project: string | null, channel: string, thread: number | null = null, message: number | null = null): string {
  return path(project === null ? { page: 'help', thread, message } : { page: 'channel', project, channel, thread, message })
}

/** So many finished tickets, items of Activity, or lines of a run are asked for. Without a number it's the latest ones. */
export type Counts = Partial<Record<'done' | 'cancelled' | 'items' | 'lines', number>>

/** What the server is asked for. `before`: also so many threads from before this message. */
export function live(address: Address, before: number | null, counts: Counts = {}): string {
  if (address.page === 'home') return path({ page: 'help', thread: null, message: null }) // there always is one
  const its = 'message' in address ? { ...address, message: null } : address
  const more = new URLSearchParams(Object.entries({ ...before !== null && { before }, ...counts }).map(([name, count]) => [name, `${count}`]))
  return path(its) + (more.size > 0 ? `?${more}` : '')
}

function numbered(part: string | undefined, address: (n: number | null) => Address | null): Address | null {
  if (part === undefined) return address(null)
  const n = number(part)
  return n === null ? null : address(n)
}

const number = (part: string | undefined) => part !== undefined && /^[0-9]{1,15}$/.test(part) ? Number(part) : null
const joined = (...parts: (string | number | null)[]) => parts.map(part => part === null ? '' : `/${encodeURIComponent(part)}`).join('')
const highlighted = (message: number | null) => message === null ? '' : `?message=${message}`
