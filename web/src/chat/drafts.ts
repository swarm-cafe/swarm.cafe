// What you've written and not sent, for each place. It survives a reload, and going to another page and back.
import type { JSONContent } from '@tiptap/core'
import type { PlaceGiven } from '../data'

export interface Draft {
  doc: JSONContent
  /** what was sent without an answer. The same text gets the same ID again, so it's never there twice */
  tried?: { id: string, text: string }
  /** it couldn't be sent. You can have been on another page when that was said */
  why?: string
}

/** `replaces`: a correction has a draft of its own. */
export const keyOf = (project: string | null, { channel, thread, ticket }: PlaceGiven, replaces: number | null = null) =>
  `draft ${JSON.stringify([project, channel, thread, ticket, replaces])}`

export function draft(key: string): Draft | null {
  try {
    return JSON.parse(sessionStorage.getItem(key) ?? 'null') as Draft | null
  } catch { // it can be switched off
    return null
  }
}

const going = new Map<string, Promise<unknown>>()

/** What is being sent from there, also by a box that is gone since you left the page. */
export const onItsWay = (key: string): Promise<unknown> | undefined => going.get(key)

export function sends(key: string, its: Promise<unknown>): void {
  const ends = () => { going.delete(key) }
  going.set(key, its)
  its.then(ends, ends)
}

/** Null forgets it. */
export function keep(key: string, its: Draft | null): void {
  try {
    if (its === null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, JSON.stringify(its))
  } catch { /* then it's only in the box */ }
}
