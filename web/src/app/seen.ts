import { useEffect, useRef } from 'react'
import type { PlaceGiven } from '../data'
import { Refused, write } from './api'

const AGAIN = 2000 // milliseconds until it's tried again, and twice as many each further time
const RARELY = 60_000

/** Marks a channel, a thread or the comments on a ticket as read up to this message. It's only on the screen while the tab is visible, so it only
 * counts then. `lost`: nothing can be sent, so it's tried again afterwards. So it is
 * with what can't be done now, such as while the swarm is starting. */
export function useSeen(project: string | null, { channel, thread, ticket }: PlaceGiven, until: number | null, lost: boolean): void {
  const sent = useRef('')
  useEffect(() => {
    if (until === null || lost) return
    let again: ReturnType<typeof setTimeout> | undefined
    let gone = false
    let pause = AGAIN
    const mark = () => {
      const what = JSON.stringify([project, channel, thread, ticket, until])
      if (document.visibilityState !== 'visible' || sent.current === what) return
      sent.current = what
      const given = { project, place: { channel, thread, ticket }, until, id: crypto.randomUUID() }
      write('seen', given).catch((error: unknown) => { // it only stays unread, so there is nothing to say
        if (error instanceof Refused && error.status === 400) return
        if (sent.current === what) sent.current = ''
        if (gone) return
        clearTimeout(again)
        again = setTimeout(mark, pause)
        pause = Math.min(pause * 2, RARELY)
      })
    }
    mark()
    document.addEventListener('visibilitychange', mark)
    return () => {
      gone = true
      clearTimeout(again)
      document.removeEventListener('visibilitychange', mark)
    }
  }, [project, channel, thread, ticket, until, lost])
}
