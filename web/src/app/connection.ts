// A stand-in for the lasting connection to the server, for tests and stories.
import type { Sent } from '../data'

export class Connection {
  static all: Connection[] = []
  static readonly CLOSED = 2
  /** what each new connection gets at once, by its address */
  static sends: ((address: URL) => Sent | null) | null = null
  readyState = 0
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  readonly url: URL

  constructor(address: string) {
    this.url = new URL(address, 'http://localhost:4747')
    Connection.all.push(this)
    const first = Connection.sends?.(this.url)
    if (first) queueMicrotask(() => { if (this.open) this.gets(first) })
  }

  static get last(): Connection { return Connection.all.at(-1)! }
  get open() { return this.readyState !== Connection.CLOSED }
  get page() { return this.url.searchParams.get('page') }

  close() { this.readyState = Connection.CLOSED }
  gets(sent: Sent) { this.readyState = 1; this.onmessage?.({ data: JSON.stringify(sent) }) }
  /** `closed`: the browser doesn't try again by itself, as when the server refused it */
  breaks(closed = false) { this.readyState = closed ? Connection.CLOSED : 0; this.onerror?.() }
}
