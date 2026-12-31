import { useContext, useState } from 'react'
import { backUp } from '../app/api'
import type { BackupShown } from '../data'
import { Row, Section, Text } from './Field'
import { ThePage } from './saves'

export function Backup({ shown: { address } }: { shown: BackupShown }) {
  const { does } = useContext(ThePage)
  const [trying, setTrying] = useState(false)
  const save = (address: string | null) => {
    setTrying(address !== null)
    return does('backup', () => backUp(address)).finally(() => setTrying(false))
  }
  return <>
    <p className="about">A copy of all settings in a private repository of yours. Sign-ins are never in it.</p>
    <Section>
      <Row at="backup" title="Repository" about={trying ? <span role="status">Trying whether it can be used…</span> : address === null ? 'Every change is pushed there' : 'Every change is pushed there. Empty it to stop that'}>
        <Text label="Repository" value={address} placeholder="github.com/you/settings" onSave={save} />
      </Row>
    </Section>
  </>
}
