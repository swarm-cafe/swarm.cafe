import { useEffect, useMemo, useState } from 'react'
import { Activity, NothingOpened } from '../activity/Activity'
import { Board } from '../board/Board'
import { Ticket } from '../board/Ticket'
import { Channel } from '../chat/Channel'
import { MessageBox } from '../chat/MessageBox'
import type { Names } from '../chat/text'
import { Thread } from '../chat/Thread'
import type { AddPage, EmployeePage, ImportPage, LeadsTo, MessageShown, Missing, Page, PlaceGiven, PostGiven, RunPage, Sent, SettingsPage, Shell, ThreadOpened, TicketShown, WorkflowPage } from '../data'
import { Frame } from '../frame/Frame'
import { Sidebar } from '../frame/Sidebar'
import { Team } from '../parts/Avatar'
import { Add } from '../projects/Add'
import { Importing } from '../projects/Importing'
import { Employee } from '../runs/Employee'
import { Run } from '../runs/Run'
import { Settings, SettingsNav } from '../settings/Settings'
import { Workflow } from '../workflow/Workflow'
import { reason, write } from './api'
import { ACTIVITY, chat, HELP, live, parse, path, type Address, type Counts, type Level } from './addresses'
import { go, remember } from './browser'
import { useCovers } from './covers'
import { useLive } from './live'
import { Lost } from './Lost'
import { Search } from './Search'
import { useSeen } from './seen'

const here = () => location.pathname + location.search

/** The website: the page of the address, and what is around it. `at`: the first address, if it isn't the browser's. */
export function App({ at }: { at?: string }) {
  const [written, setWritten] = useState(at ?? here)
  useEffect(() => {
    const moved = () => setWritten(here())
    window.addEventListener('popstate', moved)
    document.addEventListener('click', follow)
    return () => {
      window.removeEventListener('popstate', moved)
      document.removeEventListener('click', follow)
    }
  }, [])
  const address = useMemo(() => parse(written), [written])
  return address?.page === 'home' ? <Home /> : <Site written={written} address={address} />
}

/** A link to another page of the website doesn't load it again. */
function follow(event: MouseEvent): void {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  const link = (event.target as Element).closest('a')
  if (!link || link.target || link.hasAttribute('download') || link.origin !== location.origin) return
  event.preventDefault()
  go(link.pathname + link.search)
}

/** Leads to the last project, in #general. Only the swarm knows whether that is still there. */
function Home() {
  const { sent, lost } = useLive(live({ page: 'home' }, null))
  const project = sent?.shell.project
  useEffect(() => {
    if (project !== undefined) go(project === null ? chat(null, '') : chat(project, 'general'), true)
  }, [project])
  return <Empty lost={lost} />
}

function Empty({ lost }: { lost: boolean }) {
  return <Frame top={<></>} sidebar={<aside className="sidebar" />}>{lost && <Lost />}</Frame>
}

function Site({ written, address }: { written: string, address: Address | null }) {
  // the address says nothing about older threads, or a link would show others something else after a while
  const [older, setOlder] = useState<{ on: string | null, before: number } | null>(null)
  const around = address && path(alone(address))
  const before = older !== null && older.on === around ? older.before : null
  const [longer, setLonger] = useState<{ on: string | null, counts: Counts } | null>(null)
  const counts = longer !== null && longer.on === around ? longer.counts : {}
  const { sent, lost } = useLive(address ? live(address, before, counts) : written)
  const covers = useCovers()
  const [correcting, setCorrecting] = useState<Correcting | null>(null)
  const [failed, setFailed] = useState<{ its: string, why: string } | null>(null)
  const project = sent?.shell.project
  const title = sent && titled(sent)

  useEffect(() => { if (project) remember(project) }, [project])
  useEffect(() => { if (title) document.title = title }, [title])
  const found = address?.page === 'ticket' && sent?.page.page === 'board' && sent.page.ticket?.id === address.ticket ? sent.page.level : null
  useEffect(() => { // only the server knows on which board it is
    if (found !== null && address?.page === 'ticket') go(path({ ...address, page: 'board', level: found }), true)
  }, [found, address])

  if (!sent) return <Empty lost={lost} />
  const { shell, page } = sent
  const isItself = page.page === 'import' && page.project === shell.project && shell.note_leads_to === 'import' // the page says all of it
  const inSettings = address?.page === 'settings'
  const lines = <>{lost && <Lost />}{shell.note && !isItself && <p className="why">{shell.note}<Way to={inSettings && shell.note_leads_to === 'settings' ? null : shell.note_leads_to} project={shell.project} /></p>}</>
  const team = shell.employees.map(({ name }) => name)
  const current = address && entryOf(address)
  const sidebar = inSettings ? <SettingsNav shell={shell} current={current} /> : <Sidebar shell={shell} current={current} />
  const several = shell.projects.length > 1
  const frame = { sidebar, top: <Search project={shell.project} several={several} /> }
  if (page.page === 'missing') return (
    <Team value={team}>
      <Frame {...frame}>{lines}{page.why !== null && <div className="nothing"><p>{page.why}<Way to={page.leads_to} project={shell.project} /></p></div>}</Frame>
    </Team>
  )

  if (page.page === 'employee') return <Team value={team}><Frame {...frame}>{lines}<Employee page={page} /></Frame></Team>
  if (page.page === 'settings') return <Team value={team}><Frame {...frame}>{lines}<Settings key={`${page.project} ${page.title}`} page={page} /></Frame></Team>
  if (page.page === 'add') return (
    <Team value={team}><Frame {...frame}>{lines}<Add onAdded={project => go(path({ page: 'import', project }))} /></Frame></Team>
  )
  if (page.page === 'import') {
    const { project, question } = page
    const box = question && (
      <MessageBox key={question.id} project={null} place={{ channel: HELP, thread: question.id, ticket: null }} hint="Your answer" known={HELPER}
        onSend={({ text }) => write('answer_import', { project, text })} />
    )
    return <Team value={team}><Frame {...frame}>{lines}<Importing page={page} names={HELPERS} box={box} /></Frame></Team>
  }
  if (page.page === 'workflow') {
    const { project, level, ticket } = page
    return (
      <Team value={team}><Frame {...frame}>
        {lines}
        <Workflow key={`${project} ${level} ${ticket}`} page={page} onLevel={level => go(path({ page: 'workflow', project, level, ticket: null }))} />
      </Frame></Team>
    )
  }
  if (page.page === 'run') return (
    <Team value={team}><Frame {...frame}>
      {lines}
      <Run key={page.its.run} page={page} names={page.project === null ? HELPERS : tags(shell)} onMore={lines => setLonger({ on: around, counts: { lines } })} />
    </Frame></Team>
  )

  // where you write and react: on the page, or in what is opened beside Activity
  const { project: within, channel: inChannel, ticket: onTicket } = placeOf(page)
  const names = within === null ? HELPERS : tags(shell)
  const highlighted = page.page === 'activity' ? page.message : address && 'message' in address ? address.message : null
  const its = JSON.stringify(inChannel !== null ? [within, inChannel] : [within, null, onTicket])
  const correct = (message: MessageShown, thread: number | null) => setCorrecting({ its, thread, message })
  const react = (message: number, emoji: string) => {
    write('react', { project: within, message, emoji, id: crypto.randomUUID() }).then(() => setFailed(null),
      (error: unknown) => setFailed({ its, why: `Your reaction ${emoji} couldn't be saved. ${reason(error)}` }))
  }
  const box = (place: PlaceGiven, hint: string, note: string | null) => {
    const corrects = correcting?.its === its && correcting.thread === place.thread ? correcting.message : null
    // the answer to a correction can come after its box is gone, and ends no other one
    const leave = () => setCorrecting(now => now === correcting ? null : now)
    return <Box key={`${its} ${place.thread} ${corrects?.id}`} project={within} place={place} hint={hint} note={note} shell={shell} corrects={corrects} onLeave={leave} />
  }
  const alert = failed?.its === its && <p className="why" role="alert">{failed.why}</p>

  const ticketBeside = (project: string, ticket: TicketShown, onClose: () => void) => {
    const place = { channel: null, thread: null, ticket: ticket.id }
    return <>
      <Seen project={project} place={place} until={ticket.unread_to} lost={lost} />
      <Ticket key={its} project={project} ticket={ticket} names={names} highlighted={highlighted} onClose={onClose}
        onReact={ticket.can_write ? react : undefined} onCorrect={ticket.can_write ? message => correct(message, null) : undefined}
        box={ticket.can_write ? box(place, 'Leave a comment…', ticket.note) : undefined} />
    </>
  }
  const threadBeside = (opened: ThreadOpened, onClose: () => void) => {
    const { project, channel, thread, can_write: canWrite, note } = opened
    const place = { channel, thread: thread.first.id, ticket: null }
    return <>
      <Seen project={project} place={place} until={thread.unread_to} lost={lost} />
      <Thread key={`${its} ${thread.first.id}`} page={opened} thread={thread} names={names} highlighted={highlighted}
        onReact={canWrite ? react : undefined} onCorrect={canWrite ? message => correct(message, thread.first.id) : undefined}
        box={canWrite ? box(place, 'Reply', note) : undefined} onClose={onClose} />
    </>
  }

  if (page.page === 'activity') {
    const close = () => go(path(ACTIVITY))
    const side = page.thread ? threadBeside(page.thread, close) : page.ticket ? ticketBeside(page.ticket.project, page.ticket.ticket, close) : <NothingOpened />
    return (
      <Team value={team}><Frame {...frame} side={side}>
        {lines}{alert}
        <Activity page={page} several={several} onMore={items => setLonger({ on: around, counts: { items } })} />
      </Frame></Team>
    )
  }

  if (page.page === 'board') {
    const { project, level, ticket } = page
    const board = (level: Level) => path({ page: 'board', project, level, ticket: null, message: null })
    return (
      <Team value={team}><Frame {...frame} side={ticket && ticketBeside(project, ticket, () => go(board(level)))}>
        {lines}{alert}
        <Board key={`${project} ${level}`} page={page} onLevel={level => go(board(level))}
          onMore={(state, count) => setLonger({ on: around, counts: { ...counts, [state]: count } })} />
      </Frame></Team>
    )
  }

  const { channel, thread, can_write: canWrite, note } = page
  const correctFirst = (message: MessageShown) => {
    correct(message, message.id)
    if (thread?.first.id !== message.id) go(chat(page.project, channel, message.id))
  }
  const place = { channel, thread: null, ticket: null }
  return (
    <Team value={team}><Frame {...frame} side={thread && threadBeside({ ...page, thread }, () => go(chat(page.project, channel)))}>
      <Seen project={page.project} place={place} until={thread && covers ? null : page.unread_to} lost={lost} />
      {lines}{alert}
      <Channel key={its} page={page} names={names} highlighted={thread ? null : highlighted} onOlder={before => setOlder({ on: around, before })}
        onReact={canWrite ? react : undefined} onCorrect={canWrite ? correctFirst : undefined} box={canWrite ? box(place, `Message #${channel}`, note) : undefined} />
    </Frame></Team>
  )
}

/** Where what you write on this page belongs. */
function placeOf(page: Exclude<Page, Missing | AddPage | ImportPage | EmployeePage | RunPage | SettingsPage | WorkflowPage>): { project: string | null, channel: string | null, ticket: number | null } {
  switch (page.page) {
    case 'channel': return { project: page.project, channel: page.channel, ticket: null }
    case 'board': return { project: page.project, channel: null, ticket: page.ticket?.id ?? null }
    case 'activity': return { project: (page.thread ?? page.ticket)?.project ?? null, channel: page.thread?.channel ?? null, ticket: page.ticket?.ticket.id ?? null }
  }
}

/** The page without what is opened beside it. */
function alone(address: Address): Address {
  if (address.page === 'activity') return ACTIVITY
  if (address.page === 'board') return { ...address, ticket: null, message: null }
  return 'thread' in address ? { ...address, thread: null, message: null } : address
}

/** The entry of the sidebar for this page. All levels are one. */
function entryOf(address: Address): string {
  if (address.page === 'board' || address.page === 'ticket') return path({ page: 'board', project: address.project, level: 'epics', ticket: null, message: null })
  return path(address.page === 'workflow' ? { ...address, level: 'epic', ticket: null } : alone(address))
}

/** Your message that you correct, in the thread that it's in. The first message of a thread is in it too. A comment on a
 * ticket is in none. */
interface Correcting { its: string, thread: number | null, message: MessageShown }

interface BoxProps {
  project: string | null
  place: PlaceGiven
  hint: string
  note: string | null
  shell: Shell
  corrects: MessageShown | null
  onLeave: () => void
}

function Box({ project, shell, ...more }: BoxProps) {
  const known = project === null ? HELPER : { employees: shell.employees, channels: shell.channels.map(({ name }) => name) }
  return <MessageBox project={project} known={known} onSend={(given: PostGiven) => write('post', given)} {...more} />
}

/** To where you can do something about a project that doesn't work. */
function Way({ to, project }: { to: LeadsTo | null, project: string | null }) {
  if (to === null || project === null) return null
  return to === 'import' ? <> <a href={path({ page: 'import', project })}>See the import</a></>
    : <> <a href={path({ page: 'settings', project, name: 'general' })}>Open the settings</a></>
}

function Seen({ project, place, until, lost }: { project: string | null, place: PlaceGiven, until: number | null, lost: boolean }) {
  useSeen(project, place, until, lost)
  return null
}

const HELPER = { employees: [{ name: 'assistant', tag: 'assistant' }], channels: [] }
const HELPERS: Names = { assistant: null }
const tags = ({ project, employees }: Shell): Names => project === null ? {} :
  Object.fromEntries(employees.map(({ name, tag }) => [tag, path({ page: 'employee', project, name })]))

function titled({ shell, page }: Sent): string {
  const its = page.page === 'channel' ? [`#${page.channel}`, page.project]
    : page.page === 'board' ? [page.ticket ? `#${page.ticket.id} ${page.ticket.title}` : 'Board', page.project]
    : page.page === 'employee' ? [page.name, page.project]
    : page.page === 'run' ? [`${page.who} ${page.its.what}${page.its.ticket ? ` #${page.its.ticket.id}` : ''}`, page.project]
    : page.page === 'workflow' ? [page.ticket === null ? 'Workflow' : `Workflow of #${page.ticket}`, page.project]
    : page.page === 'settings' ? [page.title, 'Settings', page.project]
    : page.page === 'add' ? ['Add a project']
    : page.page === 'import' ? ['Import', page.project]
    : page.page === 'activity' ? ['Activity'] : ['swarm.cafe']
  return [...its, shell.swarm === 'default' ? null : shell.swarm].filter(part => part !== null).join(' · ')
}
