import type { Meta, StoryObj } from '@storybook/react-vite'
import { ModelChoice, Models } from './Models'
import { models, settings } from './made-up'
import { Settings } from './Settings'

const meta: Meta<typeof Models> = {
  title: 'Settings of models', component: Models, args: { shown: models },
  render: ({ shown }) => <Settings page={settings(shown)} />,
  decorators: [Story => <div style={{ display: 'flex', width: 800 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Models>

export const Usual: Story = {}
export const OfAnEmployee: Story = {
  render: () => <ModelChoice label="Model" value={{ difficulty: 'high', provider: null, model: null }} offered={models.offered} difficulties={[{ name: 'high', model: 'fable high' }]} onSave={async () => 'saved'} />,
}
export const SeveralProviders: Story = { args: { shown: { ...models, offered: [...models.offered, { name: 'other', models: ['one'], efforts: [] }], importer: { provider: 'other', model: 'one' } } } }
