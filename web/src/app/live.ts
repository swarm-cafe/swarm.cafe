import { useEffect, useRef, useState } from 'react'
import type { Sent } from '../data'
import { page, remembered } from './browser'

const AGAIN = 1000 // milliseconds until it connects again when the browser gave up

/** What the page at this address shows now, for as long as you look at it.
 *
 * Only a visible tab is connected, since a browser allows six lasting connections to a website. `sent` stays what it was
 * until there is something else: while the connection is lost, and until another page has come. */
export function useLive(address: string): { sent: Sent | null, lost: boolean } {
  const [sent, setSent] = useState<Sent | null>(null)
  const [lost, setLost] = useState(false)
  const version = useRef<string | null>(null)

  useEffect(() => {
    let source: EventSource | null = null
    let again: ReturnType<typeof setTimeout> | undefined

    const connect = () => {
      const asked = new URLSearchParams({ page: address })
      const project = remembered()
      if (project !== null) asked.set('project', project)
      const connected = source = new EventSource(`/live?${asked}`)
      connected.onmessage = (event: MessageEvent<string>) => {
        const now = JSON.parse(event.data) as Sent
        version.current ??= now.shell.version
        if (now.shell.version !== version.current) return page.reload() // the swarm was updated
        setSent(now)
        setLost(false)
      }
      connected.onerror = () => {
        setLost(true)
        if (connected.readyState !== EventSource.CLOSED) return // the browser tries again by itself
        clearTimeout(again)
        again = setTimeout(connect, AGAIN)
      }
    }
    const disconnect = () => {
      clearTimeout(again)
      source?.close()
      source = null
    }
    const looks = () => {
      if (document.visibilityState !== 'visible') disconnect()
      else if (source === null) connect()
    }

    looks()
    document.addEventListener('visibilitychange', looks)
    return () => {
      document.removeEventListener('visibilitychange', looks)
      disconnect()
    }
  }, [address])

  return { sent, lost }
}
