// What the tests in a real browser share: the swarm that they look at, and what a page may never do.
import { expect, test as base, type BrowserContext, type Locator, type Page } from '@playwright/test'

const set = (name: string): string => {
  const value = process.env[name]
  if (!value) throw new Error(`${name} isn't set. Start this with: pytest tests/site/whole -m slow`)
  return value
}
export const ADDRESS = set('ADDRESS')
/** another website on this machine, on a page of which is nothing */
export const ELSEWHERE = set('HELPER')

/** Has the test that started this do something with the swarm, such as `kill` (tests/site/whole/conftest.py). */
export async function swarm(does: string, given: Record<string, string> = {}): Promise<void> {
  const answer = await fetch(`${ELSEWHERE}/${does}`, { method: 'POST', body: JSON.stringify(given) })
  if (!answer.ok) throw new Error(`${does}: ${await answer.text()}`)
}

/** Everything that went wrong on the pages of this context. */
export class Problems {
  private found: string[] = []
  private readonly allowed: RegExp[] = []

  constructor(context: BrowserContext) {
    context.on('weberror', error => this.found.push(`${error.error().stack}`))
    context.on('console', message => { // Chromium also writes a line there for each request that was refused
      if (message.type() === 'error' || message.type() === 'warning') this.found.push(`${message.text()} (${message.location().url})`)
    })
    context.on('request', request => {
      if (!request.url().startsWith(`${ADDRESS}/`)) this.found.push(`it asked ${request.url()}`)
    })
  }

  /** What is meant to go wrong in this test. */
  allow(...these: RegExp[]): void { this.allowed.push(...these) }
  get all(): string[] { return this.found.filter(one => !this.allowed.some(allowed => allowed.test(one))) }
}

export const test = base.extend<{ problems: Problems }>({
  problems: [async ({ context }, use) => {
    const problems = new Problems(context)
    await use(problems)
    expect(problems.all, 'no page has an error').toEqual([])
  }, { auto: true }],
})
export { expect }

/** The box for a message, a reply or a comment: named after what stands in it while it's empty. */
export const box = (page: Page | Locator, hint: string | RegExp): Locator => page.getByRole('textbox', { name: hint })

export async function write(page: Page, hint: string | RegExp, text: string): Promise<void> {
  await box(page, hint).click()
  await page.keyboard.type(text)
  await page.keyboard.press('Enter')
  await expect(box(page, hint)).toHaveText('')
}

/** As from another program, since each line of it would be sent when it's typed. */
export async function paste(page: Page, hint: string | RegExp, text: string): Promise<void> {
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  await box(page, hint).click()
  await page.evaluate(text => navigator.clipboard.writeText(text), text)
  await page.keyboard.press('ControlOrMeta+v')
  await page.keyboard.press('ControlOrMeta+Enter')
  await expect(box(page, hint)).toHaveText('')
}

/** What an employee does about a message with this in it, when the message tags it. */
export const does = (...lines: string[]) => ['', '', '```sh', ...lines, '```'].join('\n')

/** What the model says that decides about your comment with this in it. */
export const decides = (what: Record<string, boolean>) => `\n\n\`\`\`script model\n${JSON.stringify(what)}\n\`\`\``

/** A message, by what is in it. */
export const message = (page: Page | Locator, text: string | RegExp): Locator => page.locator('article.message', { hasText: text })
export const thread = (page: Page): Locator => page.getByRole('complementary', { name: 'Thread' })
export const sidebar = (page: Page): Locator => page.locator('aside.sidebar')

/** Remembers that this page was never loaded again. The returned function fails when it was. */
export async function staysLoaded(page: Page): Promise<() => Promise<void>> {
  await page.evaluate(() => { document.documentElement.dataset.since = 'the beginning' })
  return async () => expect(await page.evaluate(() => document.documentElement.dataset.since), 'it was loaded again').toBe('the beginning')
}
