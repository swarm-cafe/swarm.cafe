import { useContext, useState, type ReactNode } from 'react'
import { write } from '../app/api'
import { when, whole } from '../chat/time'
import type { AccountShown, AccountsShown } from '../data'
import { Avatar } from '../parts/Avatar'
import { Button } from '../parts/Button'
import { Reason } from '../parts/Reason'
import { Row, Section } from './Field'
import { ThePage } from './saves'
import { called, GITHUB, SignIn, useBegin, Ways } from './SignIn'

/** What the swarm works with, and whether it can, as far as it knows. */
export function Accounts({ shown }: { shown: AccountsShown }) {
  const { wrong, providers, github, github_wrong: githubWrong, signing_in: signingIn, repository } = shown
  const [choosing, setChoosing] = useState(false)
  if (choosing && signingIn) setChoosing(false)
  const isIdle = !choosing && !signingIn
  const connect = () => setChoosing(true)
  return <>
    <p className="about">What your employees work with, in all projects.</p>
    {wrong !== null && <div className="note" role="alert"><p><Reason text={wrong} /></p></div>}
    <Section title="Providers">{providers.map(one => <Account key={one.name} its={one} />)}</Section>
    <Section title="Code" action={isIdle && github.length > 0 && <Button onClick={connect}>Add account</Button>}>
      {github.map(one => <Account key={one.name} its={one} />)}
      {github.length === 0 && isIdle && (
        <Row at={GITHUB} title="GitHub" picture={<Avatar name="GitHub" />} about={<State its="none">Not connected</State>}><Button onClick={connect}>Connect</Button></Row>
      )}
      {signingIn && <Row at={GITHUB} title="Connect GitHub" picture={<Avatar name="GitHub" />} below={<SignIn name={GITHUB} its={signingIn} />} />}
      {choosing && <Ways repository={repository} onLeave={() => setChoosing(false)} />}
    </Section>
    {githubWrong !== null && <p className="refused alone" role="alert"><Reason text={githubWrong} /></p>}
  </>
}

function Account({ its }: { its: AccountShown }) {
  const { name, kind, state, app, signing_in: signingIn } = its
  const { does } = useContext(ThePage)
  const { asked, begin } = useBegin(kind === 'provider' ? name : GITHUB)
  const [managing, setManaging] = useState(false)
  if (managing && (signingIn || state === 'none')) setManaging(false)
  const owner = name.split(':')[1]
  const title = kind === 'provider' ? called(name) : kind === 'account' ? 'GitHub, with your own account' : owner === undefined ? 'GitHub, as an app' : `GitHub, for ${owner}`
  const again = () => void begin(kind === 'provider' ? 'claude' : 'account', null)
  const disconnect = () => void does(name, () => write('sign_out', { name }))
  return (
    <Row at={name} title={title} picture={<Avatar name={kind === 'provider' ? called(name) : 'GitHub'} />}
      about={<State its={state}>{said(its)}{app !== null && ` · as the app ${app}`}</State>}
      below={signingIn ? <SignIn name={name} its={signingIn} /> : managing && (
        <div className="signing-in">
          <p>{kind === 'app' ? 'The key of this app is only here. Once it is disconnected, the swarm needs a new app.' : 'Once it is disconnected, whoever works with it finishes that, and nobody begins.'}</p>
          <div className="last">
            {kind !== 'app' && <Button disabled={asked} onClick={again}>Sign in again</Button>}
            <Button onClick={disconnect}>Disconnect</Button>
          </div>
        </div>
      )}>
      {!signingIn && (state === 'none' ? <Button disabled={asked} onClick={again}>Connect</Button>
        : <button type="button" className="button plain" aria-expanded={managing} aria-label={`Manage ${title}`} onClick={() => setManaging(!managing)}>{managing ? 'Close' : 'Manage'}</button>)}
    </Row>
  )
}

function State({ its, children }: { its: AccountShown['state'], children: ReactNode }) {
  return <span className={`account-state is-${its}`}>{children}</span>
}

function said({ state, since, until, employees }: AccountShown) {
  const at = (time: string) => <time dateTime={time} title={whole(time)}>{when(time)}</time>
  switch (state) {
    case 'none': return 'Not connected'
    case 'connected': return employees === 0 ? 'Connected' : `Connected · used by ${employees === 1 ? '1 employee' : `${employees} employees`}`
    case 'refused': return since === null ? 'Doesn\'t work' : <>Refused since {at(since)}. Sign in again</>
    case 'used_up': return <>Used up{since !== null && <> since {at(since)}</>}{until === null ? '. Nobody knows until when' : <>, until {at(until)}</>}</>
  }
}
