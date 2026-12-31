import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Select } from './Select'

test('the chosen value is reported', async () => {
  const onChange = vi.fn()
  render(<Select label="Branch" options={['main', 'develop']} value="main" onChange={onChange} />)
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Branch' }), 'develop')
  expect(onChange.mock.calls).toEqual([['develop']])
})

test('until something is chosen, it says so, and that cannot be chosen', () => {
  render(<Select label="Branch" options={['main']} value={null} hint="Select a branch" onChange={() => {}} />)
  expect(screen.getByRole<HTMLSelectElement>('combobox').selectedOptions[0]!.textContent).toBe('Select a branch')
  expect(screen.getByRole<HTMLOptionElement>('option', { name: 'Select a branch' }).disabled).toBe(true)
})
