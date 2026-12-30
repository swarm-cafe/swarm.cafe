import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Row, Section } from './Field'
import { signIn } from './made-up'
import { called, SignIn, Ways } from './SignIn'
import './Settings' // and its look, after that of what is in it

const meta: Meta<typeof SignIn> = {
  title: 'Signing in', component: SignIn, args: { name: 'claude' },
  render: args => <Section><Row title={called(args.name)} below={<SignIn {...args} />} /></Section>,
  decorators: [Story => <div className="settings" style={{ width: 660, padding: 20 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof SignIn>

const LINK = 'https://claude.ai/oauth/authorize?code=true'
const app = { way: 'app', repository: 'acme/shop' } as const
const own = { way: 'account' } as const

export const Prepares: Story = { args: { its: signIn() } }
export const AgreesWithoutALink: Story = { args: { its: signIn({ step: 'agrees' }) } }
export const Agrees: Story = { args: { its: signIn({ step: 'agrees', link: LINK, takes_code: true }) } }
export const WithACode: Story = {
  ...Agrees, play: async ({ canvas }) => { await userEvent.type(canvas.getByRole('textbox', { name: 'Code' }), 'abc#def') },
}
export const LooksAtTheCode: Story = { args: { its: signIn({ step: 'looks', link: LINK, takes_code: true }) } }
export const AWrongCode: Story = { args: { its: signIn({ step: 'agrees', link: LINK, takes_code: true, says: 'Claude Code says: That does not look like the full code.' }) } }
export const Tries: Story = { args: { its: signIn({ step: 'tries' }) } }
export const Works: Story = { args: { its: signIn({ step: 'works' }) } }
export const WorksButIsUsedUp: Story = { args: { its: signIn({ step: 'works', says: "For now, claude takes no more work: You've hit your session limit" }) } }
export const Failed: Story = { args: { its: signIn({ step: 'failed', wrong: 'Claude Code ended without giving a token\nTry it again' }) } }
export const AppPrepares: Story = { args: { name: 'github', its: signIn(app) } }
export const AppIsMade: Story = {
  args: { name: 'github', its: signIn({ ...app, step: 'makes', form: { action: 'https://github.com/settings/apps/new?state=s', manifest: '{}' } }) },
}
export const AppIsInstalled: Story = { args: { name: 'github', its: signIn({ ...app, step: 'installs', link: 'https://github.com/apps/swarm-cafe-1a2b/installations/new' }) } }
export const AppFromBefore: Story = {
  args: { name: 'github', its: signIn({ ...app, step: 'installs', link: 'https://github.com/apps/swarm-cafe-1a2b/installations/new', says: "the app swarm-cafe-1a2b isn't installed for acme/shop. Install it there: https://github.com/apps/swarm-cafe-1a2b/installations/new" }) },
}
export const AppFailed: Story = { args: { name: 'github', its: signIn({ ...app, step: 'failed', wrong: 'nobody is named acme on GitHub. Check the address of the repository' }) } }
export const OwnAccount: Story = { args: { name: 'github', its: signIn({ ...own, step: 'enters', code: 'ABCD-1234', link: 'https://github.com/login/device' }) } }
export const OwnAccountFailed: Story = { args: { name: 'github', its: signIn({ ...own, step: 'failed', wrong: '`gh` ended without a sign-in: failed to authenticate via web browser. Try it again' }) } }
export const OwnAccountWorks: Story = {
  args: { name: 'github', its: signIn({ ...own, step: 'works', says: "It's used from now on also where an app was: for acme. The apps stay saved." }) },
}
export const TheWaysIntoGitHub: Story = { render: () => <Section title="Code"><Ways repository="acme/shop" onLeave={() => {}} /></Section> }
