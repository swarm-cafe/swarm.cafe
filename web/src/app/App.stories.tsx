import type { Meta, StoryObj } from '@storybook/react-vite'
import { activity, question, tag } from '../activity/made-up'
import { board, epic } from '../board/made-up'
import { channel, many, shell, thread } from '../chat/made-up'
import type { ChannelPage, LeadsTo, Page, Sent, Shell } from '../data'
import { asks, importing } from '../projects/made-up'
import { building, coder } from '../runs/made-up'
import { general, settings } from '../settings/made-up'
import { ofGiftCards } from '../workflow/made-up'
import { App } from './App'
import { Connection } from './connection'

/** The pages as the server sends them. Every story gets the same one, whatever it opens. */
const gets = (page: Partial<ChannelPage> = {}, around: Partial<Shell> = {}) => shows({ ...channel, ...page }, around)
const shows = (page: Page, around: Partial<Shell> = {}) => () => {
  const sent: Sent = { shell: { ...shell, ...around }, page }
  const browsers = { EventSource: window.EventSource, fetch: window.fetch }
  Connection.sends = () => sent
  window.EventSource = Connection as unknown as typeof EventSource
  window.fetch = async () => new Response('{}')
  return () => {
    Connection.sends = null
    Object.assign(window, browsers)
  }
}
const alone = { project: null, projects: [], channels: [], employees: [], new: 0, help_unread: 1 }

const bakery: Partial<Shell> = {
  project: 'bakery', projects: [{ name: 'bakery', employees: 0, new: 0, note: 'is being imported' }, ...shell.projects], channels: [{ name: 'general', unread: 0 }], note: 'bakery is being imported.', note_leads_to: 'import',
}

const meta: Meta<typeof App> = {
  title: 'Website',
  component: App,
  parameters: { page: true },
  args: { at: '/p/shop/channels/product' },
  beforeEach: gets(),
}
export default meta
type Story = StoryObj<typeof App>

export const Channel: Story = {}
export const ThreadBesideIt: Story = { args: { at: '/p/shop/channels/product/1' }, beforeEach: gets({ thread }) }
export const NarrowWindow: Story = { ...ThreadBesideIt, decorators: [Story => <div style={{ width: 800 }}><Story /></div>] }
export const LongChannel: Story = { beforeEach: gets({ threads: many(1, 100), more: true }) }
export const BoardOfEpics: Story = { args: { at: '/p/shop/board/epics' }, beforeEach: shows(board) }
export const TicketBesideTheBoard: Story = { args: { at: '/p/shop/board/epics/18' }, beforeEach: shows({ ...board, ticket: epic }) }
export const Activity: Story = { args: { at: '/activity' }, beforeEach: shows(activity) }
export const TicketBesideActivity: Story = { args: { at: '/activity/shop/61' }, beforeEach: shows(question) }
export const ThreadBesideActivity: Story = { args: { at: '/activity/shop/55' }, beforeEach: shows(tag) }
export const ActivityInANarrowWindow: Story = { args: { at: '/activity' }, beforeEach: shows(activity), decorators: NarrowWindow.decorators }
export const TicketInPlaceOfActivity: Story = { ...TicketBesideActivity, decorators: NarrowWindow.decorators }
export const Employee: Story = { args: { at: '/p/shop/employees/coder' }, beforeEach: shows(coder) }
export const Workflow: Story = { args: { at: '/p/shop/workflow/epic?ticket=18' }, beforeEach: shows(ofGiftCards) }
export const WorkflowInANarrowWindow: Story = { ...Workflow, decorators: NarrowWindow.decorators }
export const Run: Story = { args: { at: '/p/shop/runs/43' }, beforeEach: shows(building) }
export const RunInANarrowWindow: Story = { ...Run, decorators: NarrowWindow.decorators }
export const AddAProject: Story = { args: { at: '/add' }, beforeEach: shows({ page: 'add' }) }
export const Importing: Story = { args: { at: '/p/bakery/import' }, beforeEach: shows(importing, bakery) }
export const ImportAsksYou: Story = { args: { at: '/p/bakery/import' }, beforeEach: shows(asks, bakery) }
export const Settings: Story = { args: { at: '/settings/p/shop/general' }, beforeEach: shows(settings(general)) }
export const SettingsInANarrowWindow: Story = { ...Settings, decorators: NarrowWindow.decorators }
export const ProjectDoesNotRun: Story = {
  beforeEach: gets({ note: 'What you write is read once shop runs.' }, { note: "shop doesn't run. In project.yaml, employees: there is no role “tester”.", note_leads_to: 'settings' }),
}
export const FirstImport: Story = {
  args: { at: '/p/shop/channels/general' },
  beforeEach: shows({ page: 'missing', why: null, leads_to: null }, { note: 'shop is being imported. #help says how it went.', note_leads_to: 'import', employees: [], channels: [{ name: 'general', unread: 0 }] }),
}
export const Help: Story = {
  args: { at: '/help' },
  beforeEach: gets({
    project: null, channel: 'help', threads: [{
      first: { ...channel.threads[1]!.first, author: 'assistant', text: 'Hello. I help you with the swarm itself.\n\nTo begin, add a project: I need the address of its repository.', run: null },
      replies: 0, unread: 0, last: null, who: [],
    }],
  }, alone),
}
export const ConnectionLost: Story = {
  play: async ({ canvas }) => {
    await canvas.findByText('Yes, all three languages.')
    Connection.last.breaks()
    await canvas.findByRole('status')
  },
}
const missing = (why: string, leads_to: LeadsTo | null) => () => {
  const after = gets()()
  Connection.sends = () => ({ shell, page: { page: 'missing', why, leads_to } })
  return after
}
export const NothingThere: Story = { args: { at: '/p/shop/nowhere' }, beforeEach: missing('There is nothing at /p/shop/nowhere', null) }
export const DatabaseDamaged: Story = { beforeEach: missing('The database of shop can\'t be read: file is not a database.', 'settings') }
