// Data for the tests and stories. The states and transitions are the real ones, and no ticket is.
import type { LevelName, StateName, WorkflowPage } from '../data'
import { definition } from './definition'

export const workflow = (level: LevelName, more: Partial<WorkflowPage> = {}): WorkflowPage =>
  ({ page: 'workflow', project: 'shop', level, ...definition[level], tickets: [], ticket: null, at: null, since: null, way: [], ...more })

const epics: WorkflowPage['tickets'] = [
  { id: 31, title: 'Reviews with photos', state: 'backlog' }, { id: 25, title: 'Order again with one click', state: 'in_progress' },
  { id: 22, title: 'Invoices as PDF', state: 'blocked' }, { id: 18, title: 'Gift cards by email', state: 'in_progress' }, { id: 12, title: 'Pay by card', state: 'done' },
]
const follows = (level: LevelName, tickets: WorkflowPage['tickets'], ticket: number, way: StateName[]): WorkflowPage =>
  workflow(level, { tickets, ticket, at: way.at(-1)!, since: '2026-01-05T09:41:00Z', way })

export const ofEpics = workflow('epic', { tickets: epics })
export const ofGiftCards = follows('epic', epics, 18, ['backlog', 'ready', 'in_progress'])
export const cameBackTwice = follows('task', [{ id: 42, title: 'Check the code of a gift card', state: 'qa_review' }], 42,
  ['ready', 'in_progress', 'code_review', 'in_progress', 'code_review', 'qa_review', 'in_progress', 'code_review', 'qa_review'])
export const waits = follows('epic', epics, 22, ['backlog', 'ready', 'in_progress', 'blocked', 'in_progress', 'blocked'])
