import type { ReactNode } from 'react'
import { ACTIVITY, chat, HELP, path } from '../app/addresses'
import { ProjectMenu } from '../app/ProjectMenu'
import type { Shell } from '../data'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import './Sidebar.css'

interface Props {
  shell: Shell
  /** the address of the entry that you're on */
  current: string | null
}

export function Sidebar({ shell, current }: Props) {
  const { project, channels, employees } = shell
  const entry = (to: string, sign: ReactNode, label: string, count = 0, what = 'unread') => (
    <a key={to} className={`item ${count ? 'unread' : ''}`} href={to} aria-current={to === current ? 'page' : undefined}>
      <span className="sign">{sign}</span><span className="label">{label}</span>
      {count > 0 && <span className="count" aria-label={`${count} ${what}`}>{count}</span>}
    </a>
  )
  const help = entry(chat(null, HELP), '#', HELP, shell.help_unread)
  return (
    <aside className="sidebar">
      <ProjectMenu swarm={shell.swarm} project={project} projects={shell.projects} />
      <nav>
        {entry(path(ACTIVITY), <Icon name="activity" />, 'Activity', shell.new, 'new')}
        {project === null ? <>{help}{entry(path({ page: 'add' }), <Icon name="add" />, 'Add project')}</> : <>
          {entry(path({ page: 'board', project, level: 'epics', ticket: null, message: null }), <Icon name="board" />, 'Board')}
          {entry(path({ page: 'workflow', project, level: 'epic', ticket: null }), <Icon name="workflow" />, 'Workflow')}
          <h2>Channels</h2>
          {channels.map(({ name, unread }) => entry(chat(project, name), '#', name, unread))}
          {help}
          {employees.length > 0 && <h2>Employees</h2>}
          {employees.map(({ name, working }) => entry(path({ page: 'employee', project, name }), <>
            <Avatar name={name} size="small" /><span className={`presence ${working ? 'working' : ''}`} title={working ? 'working' : undefined} />
          </>, name))}
        </>}
      </nav>
    </aside>
  )
}
