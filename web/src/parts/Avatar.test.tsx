import { render } from '@testing-library/react'
import { expect, test } from 'vitest'
import { Avatar, Team } from './Avatar'

const colours = (team: string[], names = team) => [...render(<Team value={team}>{names.map(name => <Avatar key={name} name={name} />)}</Team>)
  .container.querySelectorAll('.avatar')].map(one => /colour-\d/.exec(one.className)![0])
const usual = ['product manager', 'dev lead', 'coder', 'QA lead', 'CI agent']

test('the employees of a project get different colours as long as there are enough', () => {
  const eight = [...usual, 'Ada', 'Jürgen', 'engineering manager']
  expect(new Set(colours(usual)).size).toBe(5)
  expect(new Set(colours(eight)).size).toBe(8)
  expect(colours([...eight, 'one more'])).toHaveLength(9)
})

test('a new employee changes the colour of nobody', () => {
  expect(colours([...usual, 'Ada', 'Jürgen']).slice(0, 5)).toEqual(colours(usual))
})

test('whoever is not in the team always has the same colour too', () => {
  expect(colours(usual, ['somebody'])).toEqual(colours([], ['somebody']))
})
