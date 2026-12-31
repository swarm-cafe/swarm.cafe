import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

const NEAR = 40 // pixels from the end that still count as being there

const atEnd = (list: HTMLElement) => list.scrollHeight - list.scrollTop - list.clientHeight <= NEAR

/** Scrolls a list of messages as Slack does. It begins at the end and stays there while something comes. Otherwise what
 * you read stays where it is, also when older messages come above it. `first`, `last`: the messages at both ends. A
 * `last` that can grow is another one once it has. `yours`: you've written the last one. `content`: changes with
 * everything that can change the height. `missed`: something has come that you can't see yet. */
export function useFollow(first: number | undefined, last: number | string | undefined, yours: boolean, content: unknown) {
  const list = useRef<HTMLDivElement>(null)
  const staying = useRef(true)
  const known = useRef<{ first?: number, last?: number | string, height: number } | null>(null)
  const [missed, setMissed] = useState(false)

  useLayoutEffect(() => {
    const it = list.current
    if (!it) return
    const was = known.current
    const more = was !== null && last !== was.last
    if (more && yours) staying.current = true
    if (staying.current) it.scrollTop = it.scrollHeight
    else if (was && first !== was.first) it.scrollTop += it.scrollHeight - was.height
    if (more) setMissed(!staying.current)
    known.current = { first, last, height: it.scrollHeight }
  }, [first, last, yours, content])

  useEffect(() => { // the box below it grows with what you write
    const it = list.current
    if (!it) return
    const watching = new ResizeObserver(() => { if (staying.current) it.scrollTop = it.scrollHeight })
    watching.observe(it)
    return () => watching.disconnect()
  }, [])

  const onScroll = useCallback(() => {
    if (!list.current) return
    staying.current = atEnd(list.current)
    if (staying.current) setMissed(false)
  }, [])
  const toEnd = useCallback(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight
    staying.current = true
    setMissed(false)
  }, [])
  /** Brings an element to the middle of the list. */
  const show = useCallback((selector: string) => {
    const it = list.current?.querySelector(selector)
    if (!list.current || !it) return
    it.scrollIntoView?.({ block: 'center' })
    staying.current = atEnd(list.current)
  }, [])
  return { list, onScroll, toEnd, show, missed }
}
