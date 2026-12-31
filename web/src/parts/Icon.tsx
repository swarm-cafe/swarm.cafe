import './Icon.css'

const PATHS = {
  accounts: 'M8 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 12h9M17 12v3.500M20.500 12v2.500',
  activity: 'M6 9a6 6 0 0 1 12 0c0 6 2 7 2 7H4s2-1 2-7M10 20a2 2 0 0 0 4 0',
  add: 'M12 5v14M5 12h14',
  archive: 'M4 8h16v11H4zM3 4h18v4H3zM10 12h4',
  back: 'M14 6l-6 6 6 6',
  backup: 'M7 18h10a4 4 0 0 0 .6-8A6 6 0 0 0 6 11.5 3.5 3.5 0 0 0 7 18z',
  block: 'M4 5h16v14H4zM10 9.5L7.5 12l2.5 2.5M14 9.5l2.5 2.5-2.5 2.5',
  board: 'M5 4h2.5a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM11 4h2.5a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H11a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM17 4h2.5a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H17a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z',
  branch: 'M6 3.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4zM6 15.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4zM18 5.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4zM6 8.2v7.6M18 10.2c0 4-4 4.6-9.9 7.1',
  channel: 'M9 4L7 20M17 4l-2 16M4 9h16M4 15h16',
  checks: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM8.5 12l2.5 2.5 4.5-5',
  code: 'M8.5 7L3.5 12l5 5M15.5 7l5 5-5 5',
  correct: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4',
  done: 'M5 12.5l4.5 4.5L19 7.5',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  limits: 'M4 18a8 8 0 1 1 16 0M12 18l4-6',
  link: 'M10 14a4 4 0 0 0 5.7 0l3.5-3.5a4 4 0 0 0-5.7-5.7L12 6.3M14 10a4 4 0 0 0-5.7 0l-3.5 3.5a4 4 0 0 0 5.7 5.7l1.5-1.5',
  list: 'M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01',
  models: 'M4 8h9M17 8h3M4 16h3M11 16h9M15 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM9 14a2 2 0 1 0 0 4 2 2 0 0 0 0-4z',
  numbers: 'M10 6h10M10 12h10M10 18h10M4 4.5l1.5-.5v5M3.8 14.8c0-1.8 2.700-1.8 2.700-.2 0 1.2-2.700 2.400-2.700 3.900h2.900',
  open: 'M7 10l5 5 5-5',
  quote: 'M5 5v14M10 7h10M10 12h10M10 17h6',
  react: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM8.5 14a4 4 0 0 0 7 0M9 9.5v.5M15 9.5v.5',
  reply: 'M4 5h16v11H10l-4 4v-4H4z',
  run: 'M4 5h16v14H4zM7.5 9.5l3 2.5-3 2.5M13 15h3.5',
  search: 'M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12zM15 15l5 5',
  send: 'M4 12l16-8-6 16-3-7z',
  settings: 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.2 2.2M16.2 16.2l2.2 2.2M18.4 5.6l-2.2 2.2M7.8 16.2l-2.2 2.2',
  team: 'M9 4.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM3 20c0-3.500 2.500-6 6-6s6 2.500 6 6M16 5a3.500 3.500 0 0 1 0 6.500M18 14.500c2 .8 3 2.800 3 5.500',
  workflow: 'M4 4h5a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM15 15h5a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1v-3a1 1 0 0 1 1-1zM6.5 9v5a3 3 0 0 0 3 3H14',
}

export type IconName = keyof typeof PATHS
export const icons = Object.keys(PATHS) as IconName[]

/** Only decoration. What it stands for is said beside it, or by its button. */
export function Icon({ name }: { name: IconName }) {
  return <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d={PATHS[name]} /></svg>
}
