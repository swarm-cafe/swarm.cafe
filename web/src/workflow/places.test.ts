import { describe, expect, test } from 'vitest'
import type { LevelName } from '../data'
import { definition } from './definition'
import { area, PLACES, routes, sizeOf, type Arrow } from './places'

const LEVELS = Object.keys(definition) as LevelName[]
const arrows = (level: LevelName): Arrow[] => {
  const pairs = new Map(definition[level].transitions.map(({ source, target }) => [`${source} ${target}`, { source, target }]))
  return [...pairs.values()]
}

describe.each(LEVELS)('the drawing of the %s', level => {
  const { states } = definition[level]
  const boxes = states.map(({ name }) => ({ name, ...PLACES[level][name]!, ...sizeOf(PLACES[level][name]!) }))

  test('every state has a place, and no place is left over', () => {
    expect(Object.keys(PLACES[level]).sort()).toEqual(states.map(({ name }) => name).sort())
  })

  test('no state covers another one, and all are within the drawing', () => {
    const { width, height } = area(level)
    for (const one of boxes) {
      expect(one.x >= 0 && one.y >= 0 && one.x + one.width <= width && one.y + one.height <= height, one.name).toBe(true)
      for (const other of boxes) {
        if (one !== other) expect(one.x + one.width < other.x || other.x + other.width < one.x || one.y + one.height < other.y || other.y + other.height < one.y, `${one.name} ${other.name}`).toBe(true)
      }
    }
  })

  test('every transition has a line from its state to the other one, and crosses no state', () => {
    const { width, height } = area(level)
    const drawn = routes(level, arrows(level))
    expect(drawn.map(({ source, target }) => ({ source, target }))).toEqual(arrows(level))
    for (const { source, target, points } of drawn) {
      const near = (name: string, [x, y]: readonly [number, number]) => {
        const box = boxes.find(one => one.name === name)!
        return x >= box.x - 4 && x <= box.x + box.width + 4 && y >= box.y - 4 && y <= box.y + box.height + 4
      }
      expect(near(source, points[0]!) && near(target, points.at(-1)!), `${source} ${target}`).toBe(true)
      points.slice(1).forEach(([x, y], at) => {
        const [fromX, fromY] = points[at]!
        expect(x === fromX || y === fromY).toBe(true)
        expect(x >= 0 && x <= width && y >= 0 && y <= height).toBe(true)
        for (const box of boxes) {
          const through = Math.max(x, fromX) > box.x && Math.min(x, fromX) < box.x + box.width && Math.max(y, fromY) > box.y && Math.min(y, fromY) < box.y + box.height
          expect(through, `${source} ${target} crosses ${box.name}`).toBe(false)
        }
      })
    }
  })

  test('no two lines from one state are the same', () => {
    const lines = routes(level, arrows(level)).map(({ line }) => line)
    expect(new Set(lines).size).toBe(lines.length)
  })
})
