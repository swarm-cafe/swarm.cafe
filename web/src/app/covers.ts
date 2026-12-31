import { useSyncExternalStore } from 'react'

const NARROW = '(max-width: 999px)' // the same as in Frame.css

const watch = (changed: () => void) => {
  const width = matchMedia(NARROW)
  width.addEventListener('change', changed)
  return () => width.removeEventListener('change', changed)
}

/** Whether the window is so narrow that what is opened beside a page covers it. */
export const useCovers = () => useSyncExternalStore(watch, () => matchMedia(NARROW).matches)
