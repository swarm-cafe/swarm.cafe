import type { ReactNode } from 'react'

/** What the swarm says about something that didn't work. It has commands between two `, which are shown as code. */
export function Reason({ text }: { text: string }) {
  return <>{withCode(text)}</>
}

/** `others`: how the rest of the text is shown. */
export const withCode = (text: string, others: (part: string) => ReactNode = part => part) => text.split(/`([^`\n]+)`/).map((part, at) =>
  at % 2 === 1 ? <code key={at}>{part}</code> : <span key={at}>{others(part)}</span>)
