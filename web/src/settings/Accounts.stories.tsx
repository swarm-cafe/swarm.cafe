import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Accounts } from './Accounts'
import { account, accounts, settings, signIn } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Accounts> = {
  title: 'Settings of the accounts', component: Accounts, args: { shown: accounts },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Accounts>

const SINCE = '2026-01-04T10:30:00Z', UNTIL = '2026-01-04T15:00:00Z'

export const Connected: Story = {}
export const None: Story = { args: { shown: { ...accounts, providers: [account('claude', { state: 'none' })], github: [] } } }
export const Refused: Story = {
  args: { shown: {
    ...accounts, providers: [account('claude', { state: 'refused', since: SINCE })],
    github: [account('github:acme', { kind: 'app', app: 'swarm-cafe-1a2b', state: 'refused' }), account('github', { kind: 'account' })],
    github_wrong: 'The sign-in for GitHub doesn\'t work: GitHub gives the app swarm-cafe-1a2b no token. Choose "Add account". Until then no new epic starts, and none is merged. What has started is still built. Afterwards it goes on by itself.',
  } },
}
export const UsedUp: Story = { args: { shown: { ...accounts, providers: [account('claude', { state: 'used_up', since: SINCE, until: UNTIL })] } } }
export const Damaged: Story = {
  args: { shown: { ...accounts, wrong: '/home/you/.swarmcafe/default/sign-ins.json is damaged. Remove it, and sign in again with each account', providers: [account('claude', { state: 'none' })], github: [] } },
}
export const Managing: Story = { play: async ({ canvas }) => { await userEvent.click(canvas.getByRole('button', { name: 'Manage Claude' })) } }
export const SignsIn: Story = {
  args: { shown: { ...accounts, providers: [account('claude', { state: 'none', signing_in: signIn({ step: 'agrees', link: 'https://claude.ai/oauth/authorize', takes_code: true }) })], signing_in: signIn({ way: 'account', step: 'enters', code: 'ABCD-1234', link: 'https://github.com/login/device' }) } },
}
