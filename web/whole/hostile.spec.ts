import type { Page } from '@playwright/test'
import { ADDRESS, does, ELSEWHERE, expect, message, paste, swarm, test, thread, write } from './swarm'

const BAD = 'http://bad.example/p.png'
/** at the beginning of a line it's HTML for Markdown, and otherwise it has links too */
const HTML = `<img src="${BAD}" onerror="window.hit=1"><script>window.hit=1</script><iframe src="${BAD}"></iframe>`
const LINKS = `Look: ${HTML} ![picture](${BAD}) [one](javascript:window.hit=1) [two](data:text/html,<script>window.hit=1</script>) [three](vbscript:x)`

async function isHarmless(page: Page): Promise<void> {
  expect(await page.evaluate(() => 'hit' in window), 'it ran').toBe(false)
  await expect(page.locator('#root :is(script, iframe, img, object, embed, style, [onerror], [style*="url"])')).toHaveCount(0)
  const links = await page.locator('a').evaluateAll(links => (links as HTMLAnchorElement[]).map(({ protocol }) => protocol))
  expect(links.filter(one => !['http:', 'https:', 'mailto:'].includes(one))).toEqual([])
}

test('hostile text is only text', async ({ page }) => {
  await page.goto('/p/shop/channels/general')
  for (const text of [HTML, LINKS]) {
    await paste(page, 'Message #general', `@Ada say it${does(`swarm message {here} '${text}'`)}`)
    await message(page, '1 reply').last().getByText('1 reply').click()
    await expect(message(thread(page), 'Ada').last()).toContainText('window.hit=1')
    await isHarmless(page)
    await page.getByRole('button', { name: 'Close' }).click()
  }

  // as the title and the text of tickets, and in the record of a run
  await page.goto('/p/shop/channels/product')
  await write(page, 'Message #product', HTML)
  await page.goto('/p/shop/board/epics/1')
  await expect(page.locator('[data-card="1"]')).toContainText('<script>')
  await isHarmless(page)
  await write(page, 'Leave a comment…', 'Yes')
  await expect(page.getByRole('region', { name: 'Done', exact: true }).locator('[data-card="1"]')).toBeVisible()
  await page.goto('/p/shop/tickets/3')
  await isHarmless(page)
  await page.locator('.happened', { hasText: 'Ada' }).getByRole('link', { name: 'Run' }).first().click()
  await expect(page.getByTestId('said')).toContainText('window.hit=1')
  for (const tool of await page.locator('details.tool summary').all()) await tool.click()
  await isHarmless(page)
  for (const address of ['/activity', '/p/shop/employees/Ada', '/p/shop/workflow/epic?ticket=1', `/p/shop/employees/${encodeURIComponent(HTML)}`, `/p/${encodeURIComponent(HTML)}/channels/general`]) {
    await page.goto(address)
    await expect(page.locator('.sidebar nav')).toBeVisible()
    await isHarmless(page)
  }

  // and as a name in the settings, which somebody has written into the file
  await swarm('rename', { to: HTML })
  await page.goto('/settings/p/shop/team')
  await expect(page.getByText(HTML).first()).toBeVisible()
  await isHarmless(page)
})

test('another website can neither read nor write', async ({ page, browser }) => {
  await page.goto('/p/shop/channels/general')
  await write(page, 'Message #general', 'Only for you')
  await expect(message(page, 'Only for you')).toBeVisible()
  const before = await page.locator('article.message').count()
  const context = await browser.newContext()
  const refused: string[] = []
  context.on('response', response => { if (response.url().startsWith(ADDRESS) && response.status() === 403) refused.push(response.request().method()) })
  for (const website of ['localhost', '127.0.0.1', 'bad.example']) {
    const other = await context.newPage()
    await other.goto(ELSEWHERE.replace('localhost', website))
    const read = await other.evaluate(async address => {
      const read: string[] = []
      const page = `${address}/live?page=/p/shop/channels/general`
      const asks = async (url: string, how: RequestInit) => {
        try {
          const answer = await fetch(url, how)
          if (answer.type !== 'opaque') read.push(await answer.text())
        } catch { /* it was refused */ }
      }
      await asks(page, {})
      await asks(`${address}/api/search?words=only`, {})
      const post = JSON.stringify({ project: 'shop', place: { channel: 'general', thread: null, ticket: null }, text: 'From elsewhere', id: crypto.randomUUID?.() ?? '0'.repeat(32), replaces: null })
      for (const mode of ['cors', 'no-cors'] as const) await asks(`${address}/api/post`, { method: 'POST', mode, body: post })
      await new Promise<void>(ended => {
        const source = new EventSource(page)
        source.onmessage = event => { read.push(event.data as string); ended() }
        source.onerror = () => { source.close(); ended() }
      })
      return read
    }, ADDRESS)
    expect(read).toEqual([])

    // a form needs no permission to be sent, and a frame none to be loaded
    await other.setContent(`<iframe src="${ADDRESS}/p/shop/channels/general"></iframe><form method="post" enctype="text/plain" action="${ADDRESS}/api/post"><input name='{"project":"shop","text":"From elsewhere","more":"' value='"}'></form>`)
    await expect.poll(() => other.frames().length).toBe(2)
    await expect(other.frames()[1]!.locator('body')).not.toContainText('Only for you')
    await other.evaluate(() => document.forms[0]!.submit())
    await expect(other.locator('body')).toContainText('This is only for the website itself')
  }
  expect(refused.filter(method => method === 'POST')).toHaveLength(6) // Chromium only shows the ones that ask for no answer, and the forms

  // its name leads to this machine
  const answer = await (await context.newPage()).goto(ADDRESS.replace('localhost', 'bad.example'))
  expect(answer!.status()).toBe(403)
  await context.close()
  await write(page, 'Message #general', 'The last one')
  await expect(page.locator('article.message')).toHaveCount(before + 1)
  await expect(page.getByText('From elsewhere')).toHaveCount(0)
})
