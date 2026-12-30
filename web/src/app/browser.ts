// What the browser does for the pages, and what it remembers.

const PROJECT = 'project'

/** The project that you looked at last. */
export function remembered(): string | null {
  try {
    return localStorage.getItem(PROJECT)
  } catch { // it can be switched off
    return null
  }
}

export function remember(project: string): void {
  try {
    localStorage.setItem(PROJECT, project)
  } catch { /* then `/` leads to the first project */ }
}

/** Another page, without loading the website again. `instead`: going back passes over the one before. */
export function go(to: string, instead = false): void {
  if (instead) history.replaceState(null, '', to)
  else history.pushState(null, '', to)
  dispatchEvent(new PopStateEvent('popstate')) // the browser itself only says it when you go back
}

export const page = { reload: () => location.reload() }
