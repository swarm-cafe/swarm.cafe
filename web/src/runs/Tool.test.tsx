import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import type { SaidShown } from '../data'
import { Icon, type IconName } from '../parts/Icon'
import { tool } from './made-up'
import { Tool } from './Tool'

const shown = (its: SaidShown, goesOn = true) => {
  const onToggle = vi.fn()
  render(<Tool its={its} run="/p/my shop/runs/7" goesOn={goesOn} onToggle={onToggle} />)
  const row = document.querySelector('details')!
  row.open = true
  fireEvent(row, new Event('toggle'))
  expect(onToggle).toHaveBeenCalled()
  return row
}

test('a row opens to the input and the output', () => {
  render(<Tool its={tool(1, 'Read src/a.ts', 'file_path: src/a.ts', 'the file')} run="/p/shop/runs/7" goesOn={false} onToggle={() => {}} />)
  const row = document.querySelector('details')!
  expect([row.querySelector('b')!.textContent, row.querySelector('code')!.textContent]).toEqual(['Read', 'src/a.ts'])
  expect(screen.queryByText('the file')).toBeNull() // hundreds of them would make the page slow
  row.open = true
  fireEvent(row, new Event('toggle'))
  expect(screen.getByText('file_path: src/a.ts')).toBeTruthy()
  expect(screen.getByText('the file')).toBeTruthy()
})

test('a row has the icon of what it does', () => {
  const icon = (does: string) => {
    const { container, unmount } = render(<Tool its={tool(1, does, '', '')} run="/p/shop/runs/7" goesOn={false} onToggle={() => {}} />)
    const path = container.querySelector('summary path')!.getAttribute('d')
    unmount()
    return path
  }
  const drawn = (name: IconName) => render(<Icon name={name} />).container.querySelector('path')!.getAttribute('d')
  expect(icon('Read a.ts')).toBe(drawn('file'))
  expect(icon('Edit a.ts')).toBe(drawn('correct'))
  expect(icon('Write a.ts')).toBe(drawn('correct'))
  expect(icon('Run ls')).toBe(drawn('run'))
  expect(icon('mcp__tool')).toBe(drawn('run'))
})

test('a command that the row shows already is not there twice', () => {
  shown(tool(1, 'Run ls', 'ls', ''))
  expect(screen.getAllByText('ls')).toHaveLength(1)
  expect(screen.getByText('It printed nothing.')).toBeTruthy()
})

test('changed lines are marked', () => {
  const row = shown(tool(1, 'Edit a.ts', '- one\n+ two', 'Changed'))
  expect(row.querySelector('.del')!.textContent).toBe('- one\n')
  expect(row.querySelector('.add')!.textContent).toBe('+ two')
})

test('a tool that has not ended says so', () => {
  shown(tool(1, 'Run ls', 'ls', null))
  expect(screen.getByText('It hasn’t ended yet.')).toBeTruthy()
})

test('a tool that never ended says so', () => {
  shown(tool(1, 'Run ls', 'ls', null), false)
  expect(screen.getByText('It never ended.')).toBeTruthy()
})

test.each([true, false])('a tool whose output is in a line of its own says where it is', goesOn => {
  shown(tool(1, 'Run ls', 'ls', null, { output_below: true }), goesOn)
  expect(screen.getByText('It has ended. Its output is in the long line further down.')).toBeTruthy()
})

test('what is cut has a link to all of it', () => {
  shown(tool(1, 'Run ls', 'ls -a', 'much', { all_text: 12, all_output: 345, failed: true }))
  const links = screen.getAllByRole('link')
  expect(links.map(link => link.getAttribute('href'))).toEqual(['/api/output?run=%2Fp%2Fmy+shop%2Fruns%2F7&line=12&part=text', '/api/output?run=%2Fp%2Fmy+shop%2Fruns%2F7&line=345&part=output'])
  expect(links.every(link => link.hasAttribute('download'))).toBe(true)
  expect(screen.getByText('failed')).toBeTruthy()
})

test('nothing in it is ever interpreted', () => {
  const row = shown(tool(1, 'Run <img src=x>', '<b>x</b>', '<script>1</script>[a](javascript:1)'))
  expect(row.querySelector('img, script, a, pre b')).toBeNull()
})
