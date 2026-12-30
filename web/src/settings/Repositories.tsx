import { useContext, useState } from 'react'
import { path } from '../app/addresses'
import { write } from '../app/api'
import { go } from '../app/browser'
import type { RepositoriesShown, RepositorySet } from '../data'
import { StateSymbol } from '../board/StateSymbol'
import { Button } from '../parts/Button'
import { Icon } from '../parts/Icon'
import { Select } from '../parts/Select'
import { Repositories as Adding } from '../projects/Add'
import { Choice, More, Row, Section, Several, Text } from './Field'
import { nameOf, ThePage } from './saves'

export function Repositories({ shown: { repositories, adds }, project }: { shown: RepositoriesShown, project: string }) {
  const [adding, setAdding] = useState(false)
  const imports = path({ page: 'import', project })
  return <>
    <p className="about">Where the code of {project} is.</p>
    <Section title={repositories.length === 1 ? '1 repository' : `${repositories.length} repositories`} at="repositories" action={!adds && <Button onClick={() => setAdding(!adding)}>{adding ? 'Cancel' : 'Add repository'}</Button>}>
      {repositories.map((one, at) => <Repository key={at} at={at} its={one} project={project} others={repositories.filter(other => other !== one).map(({ name }) => name)} />)}
    </Section>
    {adds && <p className="none">Others are being added. <a href={imports}>See the import</a></p>}
    {adding && !adds && <div className="adding"><Adding to={project} onAdded={() => go(imports)} /></div>}
  </>
}

const MERGES = [{ value: 'rebase', label: 'Rebased, without a merge commit' }, { value: 'commit', label: 'With a merge commit' }]

function Repository({ at, its, project, others }: { at: number, its: RepositorySet, project: string, others: string[] }) {
  const { set, does } = useContext(ThePage)
  const [open, setOpen] = useState(false)
  const [asks, setAsks] = useState(false) // until that is answered. From then on the page says what came of it
  const { name, branch, adopting, waits } = its
  const place = nameOf(['repositories', at])
  const adopt = () => {
    setAsks(true)
    void does(place, () => write('adopt', { project, repository: name })).then(() => setAsks(false))
  }
  const parts = ['name', 'address', 'branch', 'merge', 'needs']
  const field = (key: 'name' | 'address' | 'branch', title: string, about?: string) => (
    <Row at={`${place}.${key}`} title={title} about={about}><Text label={title} value={its[key]} onSave={value => set(['repositories', at, key], value)} /></Row>
  )
  return (
    <Row at={place} except={open ? parts : []} title={name} picture={<Icon name="branch" />}
      about={<>Epics go into {branch}{adopting && <> · <a href={path({ page: 'ticket', project, ticket: adopting.id, message: null })}><StateSymbol state={adopting.state} /> Being adopted with #{adopting.id}</a></>}{waits && !adopting && !its.adopted && ' · Being adopted…'}</>}
      below={open && (
        <div className="inside">
          {field('address', 'Address')}
          {field('branch', 'Branch', 'Epics start from it, and are merged into it')}
          <Row at={`${place}.merge`} title="Merging"><Choice label="Merging" options={MERGES} value={MERGES.some(({ value }) => value === its.merge) ? its.merge : null} hint={its.merge} onSave={value => set(['repositories', at, 'merge'], value)} /></Row>
          {(others.length > 0 || its.needs !== null) && <Needs at={at} needs={its.needs} others={others} />}
          <More>{field('name', 'Name', 'What it is called in this project')}</More>
        </div>
      )}>
      {!its.adopted && !adopting && <Button disabled={asks || waits} onClick={adopt}>Adopt</Button>}
      <button type="button" className="button plain" aria-expanded={open} aria-label={`Edit ${name}`} onClick={() => setOpen(!open)}>{open ? 'Close' : 'Edit'}</button>
    </Row>
  )
}

/** Nobody has said it yet, and it needs no other one: these are two things. */
function Needs({ at, needs, others }: { at: number, needs: string[] | null, others: string[] }) {
  const { set } = useContext(ThePage)
  const [selects, setSelects] = useState(false)
  const now = needs === null ? 'unknown' : needs.length === 0 ? 'none' : 'some'
  const way = ['repositories', at, 'needs']
  const choose = (value: string) => {
    setSelects(value === 'some')
    if (value === 'none' || value === 'unknown') void set(way, value === 'none' ? [] : null)
  }
  const some = selects || now === 'some'
  return (
    <Row at={nameOf(way)} title="Needs" about="What has to be merged before it" below={some && (
      <div className="line"><Several label="Needs these" options={others} value={needs ?? []} onSave={its => { setSelects(true); return set(way, its) }} /></div>
    )}>
      <Select label="Needs" value={some ? 'some' : now} options={[{ value: 'unknown', label: 'Not said yet' }, { value: 'none', label: 'No other one' }, { value: 'some', label: 'These' }]} onChange={choose} />
    </Row>
  )
}
