import { useContext, useRef, useState } from 'react'
import { path } from '../app/addresses'
import { write } from '../app/api'
import type { GeneralShown } from '../data'
import { Button } from '../parts/Button'
import { Choice, Lines, More, Row, Section, Text, Toggle } from './Field'
import { ThePage, useDraft } from './saves'

export function General({ shown, project }: { shown: GeneralShown, project: string }) {
  const { set, does } = useContext(ThePage)
  const { approval, where, author_name: name, author_address: address, branch_prefix: prefix, archives } = shown
  const [asks, setAsks] = useState(false) // until that is answered. From then on the page says what came of it
  const [tried, setTried] = useState<string | null>(null)
  const about = tried ?? (approval === 'merge_request' ? approval : 'owner') // one setting with two fields: what is wrong is said at yours
  const approves = (who: string) => (on: boolean) => {
    setTried(who)
    return set(['approval'], on ? who : 'none')
  }
  const archive = () => {
    setAsks(true)
    void does('archive', () => write('archive', { project })).then(() => setAsks(false))
  }
  return <>
    <p className="about">How finished work gets into {project}.</p>
    <Section title="Merging">
      <Row at={about === 'owner' ? 'approval' : undefined} title="Your approval" about="Wait for you before an epic is merged">
        <Toggle label="Your approval" value={approval === 'owner'} onSave={approves('owner')} />
      </Row>
      <Row at={about === 'merge_request' ? 'approval' : undefined} title="Approval on GitHub" about="Wait for your colleagues on the merge request">
        <Toggle label="Approval on GitHub" value={approval === 'merge_request'} onSave={approves('merge_request')} />
      </Row>
      <Row at="where" title="Whole suite" about="Where everything is tested before an epic is merged">
        <Choice label="Whole suite" value={where} hint="Select where" onSave={its => set(['where'], its)}
          options={[{ value: 'machine', label: 'On this machine' }, { value: 'project', label: "In the project's CI on GitHub" }]} />
      </Row>
    </Section>
    <Section title="Code">
      <Row at="protected" title="Protected files" about={shown.has_adopted ? 'Only the product manager changes them. One path in each line' : 'Only the product manager changes them. Adopt a repository first'}>
        <Lines label="Protected files" value={shown.protected} placeholder="docs/design/**" onSave={its => set(['protected'], its)} />
      </Row>
      <Row at="author" title="Name in commits" about="Without one, it's what your Git has">
        <Author name={name} address={address} />
      </Row>
    </Section>
    <Section title="Archive">
      <Row at="archive" title={`Archive ${project}`} about={archives ? <>Being archived… You find it under <a href={path({ page: 'settings', project: null, name: 'archived' })}>Archived projects</a></> : 'It is hidden, and nothing is deleted'}>
        <Button disabled={asks || archives} onClick={archive}>Archive</Button>
      </Row>
    </Section>
    <More>
      <Section>
        <Row at="branch_prefix" title="Branches" about="How the names of the swarm's branches begin">
          <Text label="Branches" value={prefix} onSave={its => set(['branch_prefix'], its)} />
        </Row>
      </Section>
    </More>
  </>
}

/** Both or none, so they're saved together once you leave them. */
function Author({ name, address }: { name: string | null, address: string | null }) {
  const { set, forget } = useContext(ThePage)
  const both = useRef<HTMLDivElement>(null)
  const draft = useDraft({ name: name ?? '', address: address ?? '' }, ({ name, address }) =>
    set(['author'], name.trim() || address.trim() ? { name: name.trim(), address: address.trim() } : null), true)
  const field = (label: string, key: 'name' | 'address', placeholder: string) => (
    <input aria-label={label} placeholder={placeholder} value={draft.shown[key]} spellCheck={false} autoComplete="off" onChange={event => draft.type({ ...draft.shown, [key]: event.target.value })}
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing) draft.save(undefined, true)
        if (event.key === 'Escape') { draft.leave(); forget() }
      }} />
  )
  return (
    <div className="both" ref={both} onBlur={event => { if (!both.current?.contains(event.relatedTarget)) draft.save() }}>
      {field('Name in commits', 'name', 'Name')}
      {field('Address in commits', 'address', 'you@example.com')}
    </div>
  )
}
