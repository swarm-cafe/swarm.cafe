import { now } from '../now'

const MINUTE = 60_000

export const clock = (at: string) => new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

/** Beside a message there is no room for AM and PM. */
export const narrow = (at: string) => clock(at).replace(/\s*[ap]\.?m\.?$/i, '')

/** With its day when that isn't today. */
export function when(at: string, time = now()): string {
  const day = new Date(at)
  if (day.toDateString() === time.toDateString()) return clock(at)
  const year = day.getFullYear() === time.getFullYear() ? undefined : 'numeric'
  return `${day.toLocaleDateString([], { month: 'short', day: 'numeric', year })}, ${clock(at)}`
}

export const whole = (at: string) => new Date(at).toLocaleString([], { dateStyle: 'full', timeStyle: 'short' })

export function ago(at: string, time = now()): string {
  const minutes = Math.max(0, Math.round((time.getTime() - new Date(at).getTime()) / MINUTE))
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`
  return `${Math.round(minutes / 60 / 24)} d ago`
}

/** From one time to another, in words. */
export function long(from: string, to: string): string {
  const minutes = Math.max(0, Math.round((new Date(to).getTime() - new Date(from).getTime()) / MINUTE))
  if (minutes < 1) return 'less than a minute'
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`
}

export const sameDay = (one: string, other: string) => new Date(one).toDateString() === new Date(other).toDateString()

/** Whether the second one was written right after the first one. */
export const soon = (one: string, other: string) => sameDay(one, other) && new Date(other).getTime() - new Date(one).getTime() < 5 * MINUTE

export function dayLabel(at: string, time = now()): string {
  const day = new Date(at), yesterday = new Date(time)
  yesterday.setDate(time.getDate() - 1)
  if (day.toDateString() === time.toDateString()) return 'Today'
  if (day.toDateString() === yesterday.toDateString()) return 'Yesterday'
  const year = day.getFullYear() === time.getFullYear() ? undefined : 'numeric'
  return day.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric', year })
}
