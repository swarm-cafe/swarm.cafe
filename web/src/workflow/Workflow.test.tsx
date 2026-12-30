import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { LevelName, WorkflowPage } from '../data'
import { setNow } from '../now'
import { cameBackTwice, ofEpics, ofGiftCards, waits, workflow } from './made-up'
import { Workflow } from './Workflow'

beforeEach(() => setNow(new Date('2026-01-05T10:00:00Z')))
afterEach(() => setNow(null))

const shown = (page: WorkflowPage) => render(<Workflow page={page} onLevel={() => {}} />)
const state = (name: string) => screen.getByRole('button', { name })
const arrows = () => screen.queryAllByRole('button', { name: /^From / }).map(one => one.getAttribute('aria-label')!)
const about = () => screen.getByRole('complementary', { name: 'What it means' })
const pairs = (page: WorkflowPage) => new Set(page.transitions.map(({ source, target }) => `${source} ${target}`))

test('without a selection there is the normal way and the ways back', () => {
  shown(ofEpics)
  expect(arrows()).toContain('From In Progress to Product Review')
  expect(arrows()).toContain('From CI to In Progress')
  expect(arrows().filter(one => /to (Blocked|Cancelled)|From Blocked/.test(one))).toEqual([])
  expect(arrows()).not.toContain('From Backlog to Done')
  expect(about().textContent).toContain('Select a state or an arrow')
})

test('a selected state shows what it means, its rare transitions, and when each applies', async () => {
  shown(ofEpics)
  await userEvent.click(state('In Progress'))
  expect(state('In Progress').getAttribute('aria-pressed')).toBe('true')
  expect(arrows()).toEqual(expect.arrayContaining(['From In Progress to Blocked', 'From In Progress to Cancelled', 'From In Progress to Done']))
  expect(arrows()).not.toContain('From CI to Blocked')
  expect(within(about()).getByRole('heading', { name: 'In Progress' })).toBeTruthy()
  expect(about().textContent).toContain('The stories and follow-ups are built.')
  const leaving = ofEpics.transitions.filter(({ source }) => source === 'in_progress')
  expect(leaving.length).toBeGreaterThan(4)
  for (const { title, applies } of leaving) {
    expect(about().textContent).toContain(title)
    expect(about().textContent).toContain(`When ${applies.replaceAll('`', '')}`)
  }
  expect([...about().querySelectorAll('summary')].map(one => one.textContent)).toEqual(['Product Review', 'Blocked3 reasons', 'Done', 'Cancelled'])
  await userEvent.click(state('In Progress'))
  expect(about().textContent).toContain('Select a state or an arrow')
})

test('an arrow opens what it stands for', async () => {
  shown(ofEpics)
  expect(state('From CI to In Progress').getAttribute('aria-pressed')).toBe('false')
  await userEvent.click(state('From CI to In Progress'))
  expect(screen.getAllByRole('button', { pressed: true }).map(one => one.getAttribute('aria-label')).filter(Boolean)).toEqual(['From CI to In Progress', 'CI'])
  const opened = [...about().querySelectorAll('details')].filter(one => one.open)
  expect(opened.map(one => one.querySelector('summary')!.textContent)).toEqual(['In Progress3 reasons'])
  expect(opened[0]!.textContent).toContain('A model decides')
  expect(within(about()).getByRole('heading', { name: 'CI' })).toBeTruthy()
})

test('the keyboard selects too', async () => {
  shown(ofEpics)
  state('Release').focus()
  await userEvent.keyboard('{Enter}')
  expect(within(about()).getByRole('heading', { name: 'Release' })).toBeTruthy()
  expect(about().textContent).toContain('Stays in Release5 reasons')
})

test('what leads back to where a ticket was is there once', async () => {
  shown(workflow('story'))
  await userEvent.click(state('Blocked'))
  expect([...about().querySelectorAll('summary')].map(one => one.textContent)).toEqual(['Back to where it was', 'Cancelled'])
  await userEvent.click(state('From Blocked to Ready For Implementation'))
  expect([...about().querySelectorAll('details')].map(one => one.open)).toEqual([true, false])
})

test.each(['epic', 'story', 'task'] as LevelName[])('one state after the other shows every transition of the %s', async level => {
  const page = workflow(level)
  shown(page)
  const all = new Set<string>()
  for (const { name } of page.states) {
    await userEvent.click(document.querySelector(`[data-state="${name}"]`)!)
    document.querySelectorAll('[data-arrow]').forEach(one => all.add(one.getAttribute('data-arrow')!))
  }
  expect(all).toEqual(pairs(page))
})

test('a ticket has its place and its way, and its state is selected', () => {
  shown(ofGiftCards)
  expect(state('In Progress, #18 is here').getAttribute('aria-pressed')).toBe('true')
  expect([...document.querySelectorAll('.arrow.way')].map(one => one.getAttribute('data-arrow'))).toEqual(['backlog ready', 'ready in_progress'])
  expect(about().textContent).toMatch(/#18 is here\s*since/)
  expect(screen.getByText('The way of #18')).toBeTruthy()
})

test('the way goes back, and over transitions that are rare', async () => {
  const { unmount } = shown(cameBackTwice)
  const way = () => [...document.querySelectorAll('.arrow.way')].map(one => one.getAttribute('data-arrow')).sort()
  expect(way()).toEqual(['code_review in_progress', 'code_review qa_review', 'in_progress code_review', 'qa_review in_progress', 'ready in_progress'])
  unmount()
  shown(waits)
  await userEvent.click(state('Backlog'))
  expect(way()).toEqual(['backlog ready', 'blocked in_progress', 'in_progress blocked', 'ready in_progress'])
})

test('you choose a ticket, or none', async () => {
  shown(ofGiftCards)
  await userEvent.click(screen.getByRole('button', { name: '#18 Gift cards by email' }))
  const links = screen.getAllByRole('link')
  expect(links.map(one => one.getAttribute('href'))).toEqual(['/p/shop/workflow/epic', ...[31, 25, 22, 18, 12].map(id => `/p/shop/workflow/epic?ticket=${id}`)])
  expect(screen.getByRole('link', { current: true }).textContent).toContain('Gift cards by email')
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('link')).toBeNull()
})

test('without tickets there is nothing to choose, and the level can be changed', async () => {
  const onLevel = vi.fn()
  render(<Workflow page={workflow('epic')} onLevel={onLevel} />)
  expect(screen.queryByRole('button', { name: 'Choose a ticket' })).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Task' }))
  expect(onLevel).toHaveBeenCalledWith('task')
})
