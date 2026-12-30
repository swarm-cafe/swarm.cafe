import type { Page } from '@playwright/test'
import { expect, message, test, thread, write } from './swarm'

test('every page opens', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveURL('/p/shop/channels/general')
  await page.goto('/p/shop/channels/product')
  await write(page, 'Message #product', 'Carts for everybody')
  await page.goto('/p/shop/board/epics')
  await page.locator('[data-card="1"]').click()
  await write(page, 'Leave a comment…', 'Yes')
  await expect(page.getByRole('region', { name: 'Done', exact: true }).locator('[data-card="1"]')).toBeVisible()
  await page.goto('/help')
  await write(page, 'Message #help', 'Hello')
  await page.getByText('1 reply').click()
  const record = () => expect(page.getByTestId('said').locator('.tool, .says').first()).toBeVisible()
  await message(thread(page), 'Fine').hover()
  await message(thread(page), 'Fine').getByRole('link', { name: 'Show the run' }).click()
  await expect(page).toHaveURL(/^http:\/\/[^/]+\/runs\/[^/]+$/)
  await record()

  const title = (name: string | RegExp) => (page: Page) => expect(page.locator('.pane-head .title').first()).toHaveText(name)
  const heading = (name: string | RegExp) => (page: Page) => expect(page.getByRole('heading', { level: 1 })).toHaveText(name)
  const beside = (name: string) => (page: Page) => expect(page.getByRole('complementary', { name })).toBeVisible()
  const runs = page.locator('.happened a', { hasText: 'Run' })
  const pages: Record<string, (page: Page) => Promise<void>> = {
    '/activity': title('Activity'),
    '/help': title('# help'),
    ...Object.fromEntries(['general', 'product', 'instructions'].map(name => [`/p/shop/channels/${name}`, title(`# ${name}`)])),
    ...Object.fromEntries(['epics', 'stories', 'tasks'].map(level => [`/p/shop/board/${level}`, title('Board')])),
    '/p/shop/tickets/1': beside('Epic #1'),
    '/p/shop/tickets/2': beside('Story #2'),
    '/p/shop/tickets/3': beside('Task #3'),
    ...Object.fromEntries(['epic', 'story', 'task'].flatMap((level, at) => [`/p/shop/workflow/${level}`, `/p/shop/workflow/${level}?ticket=${at + 1}`].map(address => [address, title('Workflow')]))),
    ...Object.fromEntries(['Ada', 'Pam', 'Dev', 'Quinn', 'Cy'].map(name => [`/p/shop/employees/${name}`, heading(name)])),
    '/add': heading('Add a project'),
    ...Object.fromEntries(['Accounts', 'Limits', 'Models', 'Backup'].map(name => [`/settings/${name.toLowerCase()}`, heading(name)])),
    '/settings/archived': heading('Archived projects'),
    ...Object.fromEntries(['General', 'Team', 'Channels', 'Repositories', 'Checks'].map(name => [`/settings/p/shop/${name.toLowerCase()}`, heading(name)])),
  }
  for (const [address, isThere] of Object.entries(pages)) {
    await page.goto(address)
    await isThere(page)
  }

  // the runs of each ticket
  for (const ticket of [1, 2, 3]) {
    await page.goto(`/p/shop/tickets/${ticket}`)
    await expect(runs.first()).toBeVisible()
    for (const address of await runs.evaluateAll(links => links.map(link => link.getAttribute('href')!))) {
      await page.goto(address)
      await record()
      await page.goBack()
      await expect(runs.first()).toBeVisible()
    }
  }
  await page.goto('/p/shop/nothing')
  await expect(page.locator('.nothing')).toBeVisible()
})
