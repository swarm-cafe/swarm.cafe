import type { Meta, StoryObj } from '@storybook/react-vite'
import { userEvent } from 'storybook/test'
import { Add, Repositories } from './Add'

/** The answers of the server, one for each address and for adding it. */
const answers = (branches: (address: string) => object | null, added: object | null = null) => () => {
  const before = window.fetch
  window.fetch = async (to, init) => {
    const answer = to === '/api/add' ? added : branches((JSON.parse(init!.body as string) as { address: string }).address)
    if (answer === null) return new Promise<Response>(() => {}) // it takes a while
    return new Response(JSON.stringify(answer), { status: 'error' in answer ? 409 : 200 })
  }
  return () => { window.fetch = before }
}
const found = { branches: ['main', 'develop'], usual: 'main' }
const no = (why: string, field: string) => ({ error: why, field })
const SHOP = 'https://github.com/you/bakery'

const meta: Meta<typeof Add> = {
  title: 'Add a project', component: Add, args: { onAdded: () => {} }, beforeEach: answers(() => found),
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Add>

type Play = NonNullable<Story['play']>
const types = (address: string): Play => async ({ canvas }) => { await userEvent.type(await canvas.findByRole('textbox', { name: 'Address' }), `${address}{Enter}`) }
const finds: Play = async context => {
  await types(SHOP)(context)
  await context.canvas.findByRole('combobox')
}
const adds: Play = async context => {
  await finds(context)
  await userEvent.click(context.canvas.getByRole('button', { name: 'Add project' }))
}

export const Empty: Story = {}
export const Looking: Story = { beforeEach: answers(() => null), play: types(SHOP) }
export const Found: Story = { play: finds }
export const NoDefaultBranch: Story = { ...Found, beforeEach: answers(() => ({ ...found, usual: null })) }
export const WrongAddress: Story = {
  beforeEach: answers(() => no("a local folder can't be a project. Push it to a remote, such as GitHub or a server of your own, and give the address there", 'address')),
  play: async context => { await types('/home/you/bakery')(context); await context.canvas.findByRole('alert') },
}
export const TwoRepositories: Story = {
  play: async context => {
    await finds(context)
    await userEvent.click(context.canvas.getByRole('button', { name: 'Another repository' }))
    await userEvent.type(context.canvas.getAllByRole('textbox', { name: 'Address' })[1]!, 'git@example.com:you/oven.git{Enter}')
    await context.canvas.findAllByRole('button', { name: 'Remove' })
  },
}
export const Adding: Story = { play: adds }
export const MoreForAProject: Story = {
  render: args => <div className="adding"><Repositories {...args} to="shop" /></div>, play: finds,
}
export const NameIsTaken: Story = {
  beforeEach: answers(() => found, no('there is a project bakery already. Give it another name', 'name')),
  play: async context => { await adds(context); await context.canvas.findByRole('alert') },
}
export const ThereAlready: Story = {
  beforeEach: answers(() => found, no(`${SHOP}: it's there already as bakery`, 'address')),
  play: NameIsTaken.play,
}
