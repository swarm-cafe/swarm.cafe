import { useCallback, useRef, useState } from 'react'
import type { ProjectInMenu } from '../data'
import { Avatar } from '../parts/Avatar'
import { Icon } from '../parts/Icon'
import { chat, path } from './addresses'
import { useDismiss } from './dismiss'
import './ProjectMenu.css'

interface Props {
  swarm: string
  /** the selected one */
  project: string | null
  projects: ProjectInMenu[]
}

/** The projects of the swarm behind the name of the selected one, like the workspaces of Slack. */
export function ProjectMenu({ swarm, project, projects }: Props) {
  const [open, setOpen] = useState(false)
  const all = useRef<HTMLDivElement>(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(all, open, close)
  const elsewhere = projects.some(one => one.name !== project && one.new > 0)
  const settings = project === null ? 'accounts' : 'general'
  return (
    <div className="project-menu" ref={all}>
      <button type="button" className="selected" aria-expanded={open} onClick={() => setOpen(!open)}>
        {project !== null && <Avatar name={project} size="medium" />}
        <b>{project ?? 'swarm.cafe'}</b>
        <Icon name="open" />
        {elsewhere && <span className="dot" title="Something is new in another project" />}
      </button>
      {open && (
        <div className="menu" onClick={close}>
          {projects.map(one => (
            <a key={one.name} className="project" href={chat(one.name, 'general')} aria-current={one.name === project ? 'true' : undefined}>
              <Avatar name={one.name} size="medium" />
              <span className="name"><b>{one.name}</b>{below(one) && <small>{below(one)}</small>}</span>
              {one.new > 0 && <span className="count" aria-label={`${one.new} new`}>{one.new}</span>}
              {one.name === project && <Icon name="done" />}
            </a>
          ))}
          {projects.length > 0 && <hr />}
          <a href={path({ page: 'add' })}><Icon name="add" />Add project</a>
          <a href={path({ page: 'settings', project, name: settings })}><Icon name="settings" />Settings</a>
          <hr />
          <p>Swarm: <b>{swarm}</b></p>
        </div>
      )}
    </div>
  )
}

/** What is wrong with it, and else who works there. None of them are known while its settings can't be read. */
function below({ note, employees }: ProjectInMenu): string | null {
  if (note !== null) return note
  return employees === 0 ? null : employees === 1 ? '1 employee' : `${employees} employees`
}
