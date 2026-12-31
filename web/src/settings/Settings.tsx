import { useRef, type ReactNode } from 'react'
import { chat, HELP, path } from '../app/addresses'
import { sentence } from '../app/api'
import type { SettingsPage, SettingsShown, Shell } from '../data'
import { Avatar } from '../parts/Avatar'
import { Icon, type IconName } from '../parts/Icon'
import { Reason } from '../parts/Reason'
import { Accounts } from './Accounts'
import { Archived } from './Archived'
import { Backup } from './Backup'
import { Channels } from './Channels'
import { Checks } from './Checks'
import { General } from './General'
import { Limits } from './Limits'
import { Models } from './Models'
import { Repositories } from './Repositories'
import { ThePage, useSaves } from './saves'
import { Team } from './Team'
import '../frame/Sidebar.css'
import './Settings.css'

const SWARM: [string, IconName, string][] = [['accounts', 'accounts', 'Accounts'], ['limits', 'limits', 'Limits'], ['models', 'models', 'Models'], ['backup', 'backup', 'Backup'], ['archived', 'archive', 'Archived projects']]
const PROJECT: [string, IconName, string][] = [['general', 'settings', 'General'], ['team', 'team', 'Team'], ['channels', 'channel', 'Channels'], ['repositories', 'branch', 'Repositories'], ['checks', 'checks', 'Checks']]

/** The pages of the settings, in place of the sidebar. `current`: the address of the one that you're on. */
export function SettingsNav({ shell: { project, projects }, current }: { shell: Shell, current: string | null }) {
  const pages = (of: string | null, all: typeof SWARM) => all.map(([name, icon, label]) => {
    const to = path({ page: 'settings', project: of, name })
    return <a key={name} className="item" href={to} aria-current={to === current ? 'page' : undefined}><span className="sign"><Icon name={icon} /></span><span className="label">{label}</span></a>
  })
  const heading = (name: string) => <><Avatar name={name} size="small" /><span className="label">{name}</span></>
  // one that is archived isn't among the others
  const all = project === null || projects.some(({ name }) => name === project) ? projects.map(({ name }) => name) : [project, ...projects.map(({ name }) => name)]
  return (
    <aside className="sidebar settings-nav">
      <a className="back" href={project === null ? chat(null, HELP) : chat(project, 'general')}><Icon name="back" />Settings</a>
      <nav>
        <h2>Swarm</h2>
        {pages(null, SWARM)}
        {all.map(name => name === project
          ? <div key={name}><h2 className="of">{heading(name)}</h2>{pages(name, PROJECT)}</div>
          : <a key={name} className="of" href={path({ page: 'settings', project: name, name: 'general' })}>{heading(name)}</a>)}
      </nav>
    </aside>
  )
}

/** A page of them. What you change is saved at once. */
export function Settings({ page }: { page: SettingsPage }) {
  const { title, project, fixed, file, shown } = page
  const all = useRef<HTMLDivElement>(null)
  const saves = useSaves(page, all)
  return (
    <div className="settings">
      <div className="middle" ref={all}>
        <h1>{title}</h1>
        {fixed !== null && <p className="note" role="status">{fixed}. {project !== null && <a href={path({ page: 'settings', project: null, name: 'archived' })}>Archived projects</a>}</p>}
        {file !== null && file.wrong.length > 0 && (
          <div className="note" role="status">
            <p>{shown === null ? 'Nothing can be changed here until this file is right again:' : 'Something in this file is wrong:'} <code>{file.path}</code></p>
            <ul>{file.wrong.map(({ at, why }) => <li key={`${at} ${why}`}>{at ? <><code>{at}</code>: <Reason text={why} /></> : <Reason text={sentence(why)} />}</li>)}</ul>
          </div>
        )}
        <ThePage value={saves}>
          <fieldset disabled={fixed !== null}>{shown && content(shown, project ?? '')}</fieldset>
        </ThePage>
      </div>
    </div>
  )
}

function content(shown: SettingsShown, project: string): ReactNode {
  switch (shown.name) {
    case 'accounts': return <Accounts shown={shown} />
    case 'limits': return <Limits shown={shown} />
    case 'models': return <Models shown={shown} />
    case 'backup': return <Backup shown={shown} />
    case 'archived': return <Archived shown={shown} />
    case 'general': return <General shown={shown} project={project} />
    case 'team': return <Team shown={shown} project={project} />
    case 'channels': return <Channels shown={shown} />
    case 'repositories': return <Repositories shown={shown} project={project} />
    case 'checks': return <Checks shown={shown} project={project} />
  }
}
