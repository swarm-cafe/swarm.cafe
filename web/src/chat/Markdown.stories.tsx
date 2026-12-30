import type { Meta, StoryObj } from '@storybook/react-vite'
import { Markdown } from './Markdown'

const text = `**Bold**, _italic_, ~~gone~~ and \`code\` in a line.
A second line with @coder, @qa-lead and @human about #12.

# A title

1. First
2. Second
   - with a [link](https://example.com)
   - and https://example.com/a/bare/address

> Somebody said this.

\`\`\`ts
const price = (cards: number) => cards * 25 // a long line of code scrolls by itself, so it never makes the page wider
\`\`\`

---

The end.`

const meta: Meta<typeof Markdown> = {
  title: 'Message text',
  component: Markdown,
  args: { text, project: 'shop', names: { coder: '/p/shop/employees/coder', 'qa-lead': '/p/shop/employees/QA%20lead' } },
  decorators: [Story => <div style={{ width: 520 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Markdown>

export const Formatted: Story = {}
export const Tables: Story = {
  args: { text: `| Task | Who | State |
|:--|:--|--:|
| #18 The card is sent by email | @coder | done |
| #19 The card has a \`code\` | @qa-lead | 2 of 3 |

A wide one scrolls by itself:

| ${'Browser | Version | Channel | Payment | Checkout | Confirmation'} | Everything together |
|${'--|'.repeat(7)}
| Firefox | 134.0.1 | #product | 25.00 | passed | https://example.com/a/very/long/address/of/a/report | passed |

- [x] Tables
- [ ] Pictures of them` },
}
export const Hostile: Story = {
  args: { text: '<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[a link](javascript:alert(1)) and ![a picture](https://example.com/p.png)\n\n' + 'averylongword'.repeat(12) },
}
