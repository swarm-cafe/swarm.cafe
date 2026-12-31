import { useContext, useState, type ReactNode } from 'react'
import { sentence, write } from '../app/api'
import type { SignInShown, SignInWay } from '../data'
import { Button } from '../parts/Button'
import { Reason } from '../parts/Reason'
import { Row } from './Field'
import { ThePage } from './saves'

export const GITHUB = 'github'
/** As its maker writes it. */
export const called = (name: string) => name === GITHUB ? 'GitHub' : name.replace(/^./, first => first.toUpperCase())

/** Begins, and ends once the swarm has begun with it or has said why not. */
export function useBegin(name: string) {
  const { does } = useContext(ThePage)
  const [asked, setAsked] = useState(false)
  const begin = (way: SignInWay, repository: string | null) => {
    setAsked(true)
    return does(name, () => write('sign_in', { name, way, repository })).finally(() => setAsked(false))
  }
  return { asked, begin }
}

/** How far a sign-in is, and what you have to do now. `name`: of the account */
export function SignIn({ name, its }: { name: string, its: SignInShown }) {
  const { does } = useContext(ThePage)
  const { asked, begin } = useBegin(name)
  const { way, step, wrong, says, repository } = its
  const leave = () => void does(name, () => write('cancel_sign_in', { name }))
  return (
    <div className="signing-in">
      {step === 'failed' ? <p className="wrong" role="alert"><Reason text={sentence(wrong ?? '')} /></p> : <Now name={name} its={its} />}
      {says !== null && <p className="says" role="status"><Reason text={sentence(says)} /></p>}
      <div className="last">
        {step === 'failed' && <Button disabled={asked} onClick={() => void begin(way, repository)}>Try again</Button>}
        <Button onClick={leave}>{step === 'works' || step === 'failed' ? 'Close' : 'Cancel'}</Button>
      </div>
    </div>
  )
}

function Now({ name, its: { way, step, link, code, takes_code: takes, form, repository } }: { name: string, its: SignInShown }) {
  const who = called(name)
  switch (step) {
    case 'prepares':
      return <p role="status">{way === 'claude' ? 'Getting ready. The first time, that takes a few minutes…' : 'Asking GitHub…'}</p>
    case 'agrees':
    case 'looks':
      return <>
        <p>Agree on the page of {who} that the swarm may use your account. {link === null ? 'It may have opened by itself. If not, its link comes here in a moment.' : 'If it hasn\'t opened by itself, open it here.'}</p>
        {link !== null && <Leads to={link}>Open the page of {who}</Leads>}
        {takes && <Code name={name} />}
        {step === 'looks' && <p role="status">{who} looks at the code…</p>}
      </>
    case 'makes':
      return <>
        <p>GitHub makes an app for the swarm, and you agree to it there. First <a href="https://github.com/login" target="_blank" rel="noreferrer">sign in to GitHub</a> in this browser, if you aren't.</p>
        {form && <form method="post" action={form.action} target="_blank" rel="noopener">
          <input type="hidden" name="manifest" value={form.manifest} />
          <button className="button main">Make the app on GitHub</button>
        </form>}
      </>
    case 'installs':
      return <>
        <p>Install the app for {repository} on GitHub, if it doesn't ask you by itself. This page goes on once that's done.</p>
        {link !== null && <Leads to={link}>Install the app</Leads>}
      </>
    case 'enters':
      return <>
        <p>Enter this code at GitHub. This page goes on once you've agreed there.</p>
        <p className="at-github">{code}</p>
        {link !== null && <Leads to={link}>Open GitHub</Leads>}
      </>
    case 'tries': return <p role="status">Trying whether it works…</p>
    case 'works': return <p role="status">It works, and it's saved.</p>
    case 'failed': return null
  }
}

const Leads = ({ to, children }: { to: string, children: ReactNode }) =>
  <a className="button main" href={to} target="_blank" rel="noreferrer">{children}</a>

/** It's only sent, and gone from the page then. */
function Code({ name }: { name: string }) {
  const { does } = useContext(ThePage)
  const [code, setCode] = useState('')
  const send = () => {
    if (!code.trim()) return
    void does(name, () => write('sign_in_code', { name, code })).then(ended => { if (ended === 'saved') setCode('') })
  }
  return (
    <label className="code">
      If the page gives you a code, paste it here
      <span>
        <input aria-label="Code" value={code} spellCheck={false} autoComplete="off" autoCapitalize="off" onChange={event => setCode(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing) send() }} />
        <Button disabled={!code.trim()} onClick={send}>Send</Button>
      </span>
    </label>
  )
}

/** The two ways into GitHub. `repository`: the one that it's probably for */
export function Ways({ repository, onLeave }: { repository: string | null, onLeave: () => void }) {
  const { asked, begin } = useBegin(GITHUB)
  const [its, setIts] = useState(repository ?? '')
  const app = () => { if (!asked) void begin('app', its.trim()) }
  return <>
    <Row at="repository" title="As an app of its own" about="For the repositories that you choose. You can approve its pull requests">
      <input aria-label="Repository" placeholder="owner/name" value={its} spellCheck={false} autoComplete="off" autoCapitalize="off" onChange={event => setIts(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && !event.repeat && !event.nativeEvent.isComposing) app() }} />
      <Button disabled={asked} onClick={app}>Make an app</Button>
    </Row>
    <Row at={GITHUB} title="With your own account" about={<>For all that you can reach. The pull requests are your own, so you can't approve them on GitHub. It needs GitHub's command <code>gh</code> on the machine of the swarm</>}>
      <Button disabled={asked} onClick={() => void begin('account', null)}>Use your account</Button>
    </Row>
    <div className="signing-in"><div className="last"><Button onClick={onLeave}>Cancel</Button></div></div>
  </>
}
