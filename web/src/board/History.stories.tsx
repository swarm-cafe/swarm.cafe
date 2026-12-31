import type { Meta, StoryObj } from '@storybook/react-vite'
import { Message } from '../chat/Message'
import { History } from './History'
import { epic, happened, task } from './made-up'

const meta: Meta<typeof History> = {
  title: 'History',
  component: History,
  args: { project: 'shop', ticket: 18, names: {}, history: epic.history, comments: epic.comments, comment: message => <Message message={message} place={{ project: 'shop', ticket: 18 }} names={{}} /> },
  decorators: [Story => <div style={{ width: 452, padding: 12 }} className="ticket-pane"><Story /></div>],
}
export default meta
type Story = StoryObj<typeof History>

export const WithComments: Story = {}
export const OfATask: Story = { args: { history: task.history, comments: [] } }
export const WithNotes: Story = {
  args: {
    history: [
      ...epic.history,
      happened('05T10:02', 'QA lead', 'attached a note', 57, 'The tests of the email need the **template** of #45:\n\n- `logo.png` is only there after the build\n- without it, they are skipped'),
      { ...happened('05T10:05', 'coder', 'attached a note', 58, `${'The amounts are saved in cents, and the old orders have them in euros. '.repeat(8)}So`), all_note: 88 },
    ],
  },
}
export const LongTexts: Story = {
  args: {
    comments: [],
    history: [
      happened('05T09:00', null, 'You were asked', 4, 'Ben wants a change on the merge request, and it isn\'t clear what is meant:\n\n> The button is in the wrong place\n\nShould it be made, and how?'),
      happened('05T09:10', 'the one that looks after every translation', 'couldn\'t finish: the provider said shop/translations/a_file_with_a_very_long_name_that_has_no_space_in_it_at_all.py isn\'t there', 5),
      happened('05T09:20', 'You', 'replied', null, 'Below the price, as in #12.'),
    ],
  },
}
