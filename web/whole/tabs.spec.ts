import type { Page } from '@playwright/test'
import { expect, message, test, write } from './swarm'

const TABS = 10 // a browser only allows six lasting connections to a website

test('each of ten tabs shows a new message once it is visible', async ({ context }) => {
  // Without a window, Chromium takes every tab for a visible one. So the tabs are told what a window would tell them
  await context.addInitScript(() => {
    let now: DocumentVisibilityState = 'hidden'
    Object.defineProperty(document, 'visibilityState', { get: () => now })
    Object.defineProperty(document, 'hidden', { get: () => now === 'hidden' })
    document.addEventListener('look', event => {
      now = (event as CustomEvent<DocumentVisibilityState>).detail
      document.dispatchEvent(new Event('visibilitychange'))
    })
  })
  const becomes = (tab: Page, what: DocumentVisibilityState) => tab.evaluate(what => { document.dispatchEvent(new CustomEvent('look', { detail: what })) }, what)
  const tabs: Page[] = []
  for (let n = 0; n < TABS; n++) {
    const tab = await context.newPage()
    await tab.goto('/p/shop/channels/general')
    await becomes(tab, 'visible')
    await expect(tab.getByText('Nobody has written here yet.')).toBeVisible()
    await becomes(tab, 'hidden')
    tabs.push(tab)
  }
  const [first, ...others] = tabs as [Page, ...Page[]]
  await becomes(first, 'visible')
  await write(first, 'Message #general', 'Good morning')
  await expect(message(first, 'Good morning')).toBeVisible()
  await becomes(first, 'hidden')
  for (const tab of others) {
    await expect(message(tab, 'Good morning')).toHaveCount(0) // it isn't connected
    await becomes(tab, 'visible')
    await expect(message(tab, 'Good morning')).toBeVisible({ timeout: 10_000 })
    await becomes(tab, 'hidden')
  }
})
