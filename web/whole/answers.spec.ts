import { decides, does, expect, message, paste, test, thread, write } from './swarm'

test('you are answered in a channel and in a thread', async ({ page }) => {
  await page.goto('/p/shop/channels/general')
  await write(page, 'Message #general', '@Ada are you there?')
  const asked = message(page.getByTestId('messages'), 'are you there?')
  await expect(asked.getByText('1 reply')).toBeVisible()
  await asked.getByText('1 reply').click()
  await expect(message(thread(page), 'Fine')).toContainText('Ada')
  await write(page, 'Reply', '@Dev and you?')
  await expect(message(thread(page), 'Fine')).toHaveCount(2)
  await expect(message(thread(page), 'Fine').last()).toContainText('Dev')
  await expect(asked.getByText('3 replies')).toBeVisible()
})

test('you are answered on a ticket', async ({ page }) => {
  await page.goto('/p/shop/channels/product')
  await write(page, 'Message #product', 'Carts for everybody')
  await expect(page.getByText('1 reply')).toBeVisible()
  await page.goto('/p/shop/board/epics')
  await page.getByRole('link', { name: 'Carts for everybody' }).click()
  const ticket = page.getByRole('complementary', { name: 'Epic #1' })
  await paste(page, 'Leave a comment…', `@Dev is that much work?${decides({ agreed: false })}`)
  await expect(message(ticket, 'Fine')).toContainText('Dev')
  await expect(page.locator('[data-card="1"]').getByRole('img', { name: '2 comments' })).toBeVisible()
})

test('you answer from Activity', async ({ page }) => {
  await page.goto('/p/shop/channels/general')
  await paste(page, 'Message #general', `@Quinn ask me something${does("swarm message {here} '@human Red or blue?'")}`)
  const entry = page.getByRole('link', { name: 'Activity' })
  await expect(entry.getByLabel(/ new$/)).toBeVisible()
  await entry.click()
  const item = page.locator('.activity-item', { hasText: 'Red or blue?' })
  await expect(item).toContainText('Waits for your answer')
  await expect(item.getByRole('img', { name: 'new' })).toBeVisible()
  await item.click()
  await expect(message(thread(page), 'Red or blue?').last()).toContainText('Quinn')
  await expect(item.getByRole('img', { name: 'new' })).toHaveCount(0)
  await expect(item).toContainText('Waits for your answer') // it's only read
  await write(page, 'Reply', 'Blue')
  await expect(message(thread(page), 'Blue').last()).toContainText('You')
  await expect(item).not.toContainText('Waits for your answer')

  // and what a ticket waits for
  const epic = page.locator('.activity-item', { hasText: 'Do you agree to it?' })
  await expect(epic).toContainText('Waits for your yes')
  await epic.click()
  await paste(page, 'Reply', `Yes\n\nwakes: pam${does('swarm agreed 1 "Yes"')}`)
  await expect(epic).not.toContainText('Waits for your yes')
  await page.goto('/p/shop/board/epics')
  await expect(page.getByRole('region', { name: 'Backlog', exact: true })).toHaveCount(0)
})
