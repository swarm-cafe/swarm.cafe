import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { ProjectMenu } from './ProjectMenu'

const projects = [{ name: 'shop', employees: 5, new: 1, note: null }, { name: 'QA lead', employees: 5, new: 2, note: 'doesn\'t run' }]

test('it opens to all projects, adding one, the settings and the name of the swarm', async () => {
  render(<ProjectMenu swarm="second" project="shop" projects={projects} />)
  expect(screen.queryByRole('link')).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: /shop/ }))
  expect(screen.getAllByRole('link').map(a => a.getAttribute('href'))).toEqual(
    ['/p/shop/channels/general', '/p/QA%20lead/channels/general', '/add', '/settings/p/shop/general'])
  expect(screen.getByRole('link', { current: true }).textContent).toContain('shop')
  expect(screen.getByRole('link', { name: /QA lead/ }).textContent).toMatch(/doesn't run.*2/)
  expect(screen.getByRole('link', { current: true }).textContent).toContain('5 employees')
  expect(screen.getByText('second')).toBeTruthy()
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('link')).toBeNull()
})

test('it closes when you choose one or click elsewhere', async () => {
  render(<><ProjectMenu swarm="default" project="shop" projects={projects} /><p>elsewhere</p></>)
  const button = screen.getByRole('button', { name: /shop/ })
  await userEvent.click(button)
  await userEvent.click(screen.getByText('elsewhere'))
  expect(screen.queryByRole('link')).toBeNull()
  await userEvent.click(button)
  await userEvent.click(screen.getByRole('link', { name: /QA lead/ }))
  expect(screen.queryByRole('link')).toBeNull()
})

test('it says when something is new in another project, not in this one', () => {
  const { rerender } = render(<ProjectMenu swarm="default" project="shop" projects={projects} />)
  expect(screen.getByTitle('Something is new in another project')).toBeTruthy()
  rerender(<ProjectMenu swarm="default" project="QA lead" projects={[projects[1]!]} />)
  expect(screen.queryByTitle('Something is new in another project')).toBeNull()
})

test('without a project it leads to adding one and to the settings of the swarm', async () => {
  render(<ProjectMenu swarm="default" project={null} projects={[]} />)
  await userEvent.click(screen.getByRole('button'))
  expect(screen.getAllByRole('link').map(a => a.getAttribute('href'))).toEqual(['/add', '/settings/accounts'])
})
