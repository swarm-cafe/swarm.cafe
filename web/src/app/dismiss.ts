import { useEffect, type RefObject } from 'react'

/** Closes a menu with Escape, and with a click anywhere outside of `within`. */
export function useDismiss(within: RefObject<HTMLElement | null>, open: boolean, close: () => void): void {
  useEffect(() => {
    if (!open) return
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    const press = (event: MouseEvent) => { if (!within.current?.contains(event.target as Element)) close() }
    document.addEventListener('keydown', key)
    document.addEventListener('mousedown', press)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('mousedown', press)
    }
  }, [within, open, close])
}
