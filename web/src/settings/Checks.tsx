import { useContext, useState } from 'react'
import { setScript } from '../app/api'
import type { ChecksShown, ScriptShown } from '../data'
import { Button } from '../parts/Button'
import { Count, Lines, More, Row, Section, Text } from './Field'
import { nameOf, ThePage } from './saves'

const SCRIPTS = { check: ['Check', 'After every change'], verify: ['Whole suite', 'Before an epic is merged'], requirements: ['Requirements', 'What has to be observed when something is merged or released'] } as const

export function Checks({ shown, project }: { shown: ChecksShown, project: string }) {
  const { set } = useContext(ThePage)
  const { scripts, adopted, caches } = shown
  const [open, setOpen] = useState(false)
  const own = scripts.length === 0 && adopted.length > 0
  const silence = (gate: 'check' | 'verify', title: string, value: number | null) => (
    <Row at={`${gate}.silence_minutes`} title={title} about="How long it may print nothing before it's stopped">
      <Count label={`Silence of ${gate === 'check' ? 'the check' : 'the whole suite'}`} value={value} unit="minutes" onSave={its => set([gate, 'silence_minutes'], its)} />
    </Row>
  )
  return <>
    <p className="about">What has to pass before anything is merged.{!own && ' The import has set it up.'}</p>
    {adopted.length > 0 && <p className="none">{names(adopted)} {adopted.length === 1 ? 'has its' : 'have their'} own checks, in the repository.</p>}
    {!own && <Section>
      {scripts.map(one => <Script key={one.name} its={one} project={project} />)}
      <Row at="tools" except={open ? ['base', 'setup', 'caches'] : []} title="Tools" about={`From ${shown.base ?? 'no image'}`} below={open && (
        <div className="inside">
          <Row at="tools.base" title="Image" about="Debian or Ubuntu, with the project's tools"><Text label="Image" value={shown.base} onSave={its => set(['tools', 'base'], its)} /></Row>
          <Row at="tools.setup" title="Installed on top" about="Shell lines, run as root when the image is built"><Lines label="Installed on top" value={shown.setup} placeholder="apt-get install -y just" onSave={its => set(['tools', 'setup'], its)} /></Row>
          {caches.map(({ variable, folder }) => (
            <Row key={variable} at={nameOf(['tools', 'caches', variable])} title={variable} about="Its packages are kept between runs">
              <Text label={`Folder of ${variable}`} value={folder} onSave={its => set(['tools', 'caches', variable], its)} />
              <button type="button" className="leave" aria-label={`Remove ${variable}`} onClick={() => void set(['tools', 'caches', variable], null)}>✕</button>
            </Row>
          ))}
          <NewCache there={caches.map(({ variable }) => variable)} />
        </div>
      )}>
        <button type="button" className="button plain" aria-expanded={open} aria-label="Edit the tools" onClick={() => setOpen(!open)}>{open ? 'Close' : 'Edit'}</button>
      </Row>
    </Section>}
    <Section title="For the employees"><Script its={shown.requirements} project={project} /></Section>
    {!own && <More><Section title="Silence">{silence('check', 'Check', shown.check_minutes)}{silence('verify', 'Whole suite', shown.verify_minutes)}</Section></More>}
  </>
}

const names = (all: string[]) => all.length < 2 ? all.join('') : `${all.slice(0, -1).join(', ')} and ${all.at(-1)}`

/** Saved with "Done". When somebody else has changed it meanwhile, you get that, and what you wrote stays below it. */
function Script({ its, project }: { its: ScriptShown, project: string }) {
  const { does, forget } = useContext(ThePage)
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<{ text: string, seen: string } | null>(null)
  const [lost, setLost] = useState<string | null>(null)
  const [title, about] = SCRIPTS[its.name]
  const close = () => { setOpen(false); setDraft(null); setLost(null); forget() }
  const done = async () => {
    if (draft === null || draft.text === its.text && draft.seen === its.seen) return close()
    const ended = await does(its.name, () => setScript({ project, name: its.name, ...draft }))
    if (ended === 'saved') close()
    if (ended === 'changed') { setLost(draft.text); setDraft(null) }
  }
  return (
    <Row at={its.name} except={['silence_minutes']} title={title} about={about} later={its.later} why={its.wrong} below={open && (
      <div className="script">
        <textarea aria-label={title} autoFocus spellCheck={false} rows={8} value={draft === null ? its.text : draft.text}
          onChange={event => setDraft({ text: event.target.value, seen: draft === null ? its.seen : draft.seen })} />
        {lost !== null && <><p>This is what you wrote:</p><pre>{lost}</pre></>}
        <div className="last"><Button onClick={close}>Cancel</Button><Button kind="main" onClick={() => void done()}>Done</Button></div>
      </div>
    )}>
      {!open && its.wrong === null && <button type="button" className="button plain" aria-label={`Edit ${title.toLowerCase()}`} onClick={() => setOpen(true)}>{its.name === 'requirements' ? 'Edit' : 'Edit script'}</button>}
    </Row>
  )
}

function NewCache({ there }: { there: string[] }) {
  const { set } = useContext(ThePage)
  const [variable, setVariable] = useState('')
  const [folder, setFolder] = useState('')
  const its = variable.trim()
  const ready = its !== '' && folder.trim() !== '' && !there.includes(its)
  const add = () => { void set(['tools', 'caches', its], folder.trim()).then(ended => { if (ended === 'saved') { setVariable(''); setFolder('') } }) }
  return (
    <Row at={ready ? nameOf(['tools', 'caches', its]) : 'tools.caches'} title="Kept between runs" about="A variable or a path, and a name for its folder" why={there.includes(its) ? `${its} is there already` : null}>
      <input aria-label="Variable or path" placeholder="CARGO_HOME" value={variable} spellCheck={false} autoComplete="off" onChange={event => setVariable(event.target.value)} />
      <input aria-label="Folder" placeholder="cargo" value={folder} spellCheck={false} autoComplete="off" onChange={event => setFolder(event.target.value)} />
      <Button disabled={!ready} onClick={add}>Add</Button>
    </Row>
  )
}
