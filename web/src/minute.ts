import { useEffect, useReducer } from 'react'
import { now } from './now'

const MINUTE = 60_000 // milliseconds

/** The time, again each minute. For what says how long something has lasted, since nothing arrives while an agent thinks. */
export function useNow(): Date {
  const [, again] = useReducer((times: number) => times + 1, 0)
  useEffect(() => {
    const each = setInterval(again, MINUTE)
    return () => clearInterval(each)
  }, [])
  return now()
}
