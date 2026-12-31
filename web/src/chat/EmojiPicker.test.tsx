import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { EmojiPicker } from './EmojiPicker'

const picker = () => {
  const [onPick, onClose] = [vi.fn(), vi.fn()]
  render(<EmojiPicker onPick={onPick} onClose={onClose} />)
  return { onPick, onClose, field: screen.getByPlaceholderText('Search emoji') }
}

test('it finds one by its name', async () => {
  const { onPick, field } = picker()
  await userEvent.type(field, 'rock')
  await userEvent.click(screen.getByRole('button', { name: 'rocket' }))
  expect(onPick).toHaveBeenCalledWith('🚀')
})

test('any emoji can be picked: from all of them, or by typing it', async () => {
  const { onPick, field } = picker()
  await userEvent.click(screen.getByRole('button', { name: '🦔' }))
  await userEvent.type(field, '👩‍💻{Enter}')
  expect(onPick.mock.calls).toEqual([['🦔'], ['👩‍💻']])
})

test('a word that no emoji has picks nothing', async () => {
  const { onPick, field } = picker()
  await userEvent.type(field, 'nothing like it{Enter}')
  expect(onPick).not.toHaveBeenCalled()
  expect(screen.getByText(/No emoji with this name/)).toBeTruthy()
})

test('Escape and a click elsewhere close it', async () => {
  const { onClose } = picker()
  await userEvent.keyboard('{Escape}')
  await userEvent.click(document.body)
  expect(onClose).toHaveBeenCalledTimes(2)
})
