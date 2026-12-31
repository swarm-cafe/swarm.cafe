import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { shell } from '../chat/made-up'
import { Sidebar } from './Sidebar'

test('it lists Activity, the board, the workflow, the channels, #help and the employees, in this order', () => {
  render(<Sidebar shell={{ ...shell, help_unread: 1 }} current={null} />)
  const entries = [...screen.getByRole('navigation').querySelectorAll('a, h2')]
  expect(entries.map(e => e.querySelector('.label')?.textContent ?? e.textContent)).toEqual(
    ['Activity', 'Board', 'Workflow', 'Channels', 'general', 'product', 'dev', 'help', 'Employees',
      'product manager', 'dev lead', 'coder', 'QA lead', 'CI agent'])
  expect(entries.filter(e => e.tagName === 'A').map(a => a.getAttribute('href'))).toEqual([
    '/activity', '/p/shop/board/epics', '/p/shop/workflow/epic', '/p/shop/channels/general', '/p/shop/channels/product', '/p/shop/channels/dev', '/help',
    '/p/shop/employees/product%20manager', '/p/shop/employees/dev%20lead', '/p/shop/employees/coder', '/p/shop/employees/QA%20lead', '/p/shop/employees/CI%20agent'])
})

test('it counts what is new, says who is working, and marks where you are', () => {
  render(<Sidebar shell={shell} current="/p/shop/channels/general" />)
  expect(screen.getAllByLabelText(/unread|new/).map(c => c.textContent)).toEqual(['4', '2', '1'])
  expect(screen.getByRole('link', { current: 'page' }).textContent).toContain('general')
  expect(screen.getAllByTitle('working')).toHaveLength(1)
  expect(screen.getByRole('link', { name: /coder/ }).querySelector('.presence.working')).toBeTruthy()
})
