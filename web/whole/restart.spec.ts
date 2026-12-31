import { box, expect, message, staysLoaded, swarm, test, write } from './swarm'

test('the swarm is killed and started again, and the open page catches up', async ({ page, context, problems }) => {
  // what Chromium writes itself while nobody is there
  problems.allow(/net::ERR_(CONNECTION_REFUSED|INCOMPLETE_CHUNKED_ENCODING|CONNECTION_RESET|EMPTY_RESPONSE)/)
  await page.goto('/p/shop/channels/product')
  await write(page, 'Message #product', 'Carts for everybody')
  await expect(page.getByText('1 reply')).toBeVisible()
  const board = await context.newPage()
  await board.goto('/p/shop/board/epics/1')
  await write(board, 'Leave a comment…', 'Yes')
  await swarm('held', { name: 'build' })
  const stay = [await staysLoaded(page), await staysLoaded(board)]

  await swarm('kill')
  for (const one of [page, board]) await expect(one.getByText('The connection to the swarm is lost')).toBeVisible()
  await expect(message(page, 'Carts for everybody')).toBeVisible() // what was there stays
  await box(page, 'Message #product').click()
  await page.keyboard.type('Written meanwhile')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('alert')).toContainText('Send it again')
  await expect(box(page, 'Message #product')).toHaveText('Written meanwhile')

  await swarm('start')
  for (const one of [page, board]) await expect(one.getByText('The connection to the swarm is lost')).toHaveCount(0)
  await box(page, 'Message #product').press('Enter')
  await expect(box(page, 'Message #product')).toHaveText('')
  await expect(message(page, 'Written meanwhile')).toHaveCount(1)
  await swarm('go', { name: 'build' })
  await expect(board.getByRole('region', { name: 'Done', exact: true }).locator('[data-card="1"]')).toBeVisible()
  for (const stays of stay) await stays()
})
