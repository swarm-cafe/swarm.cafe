// Where the states are in the drawing, and how the arrows go around them. Only the places are given by hand.
import type { LevelName, StateName } from '../data'

export interface Place { x: number, y: number }
export interface Arrow { source: StateName, target: StateName }
type Point = readonly [number, number]
export interface Route extends Arrow {
  points: Point[]
  /** the attribute `d` of its path, and of its head */
  line: string
  head: string
}

const HEIGHT = 40, ROW = 84, MARGIN = 24
const COLUMN = { x: 150, width: 230 }, SIDE = { x: 460, width: 150 }
const row = (n: number): Place => ({ x: COLUMN.x, y: MARGIN + ROW * n })
/** Between two rows, so that a line from a state in the column goes past. */
const beside = (n: number): Place => ({ x: SIDE.x, y: MARGIN + ROW * (n + 0.5) })

/** The upper left corner of each state: the way of the work from top to bottom, and the other two beside it. */
export const PLACES: Record<LevelName, Partial<Record<StateName, Place>>> = {
  epic: {
    backlog: row(0), ready: row(1), in_progress: row(2), product_review: row(3), code_review: row(4), qa_review: row(5), ci: row(6), release: row(7), done: row(8),
    blocked: beside(3), cancelled: beside(5),
  },
  story: { backlog: row(0), ready: row(1), in_progress: row(2), product_review: row(3), done: row(4), blocked: beside(1), cancelled: beside(2) },
  task: { ready: row(0), in_progress: row(1), code_review: row(2), qa_review: row(3), ci: row(4), release: row(5), done: row(6), blocked: beside(2), cancelled: beside(4) },
}

export const sizeOf = ({ x }: Place) => ({ width: x === SIDE.x ? SIDE.width : COLUMN.width, height: HEIGHT })
export const area = (level: LevelName) => ({ width: 650, height: Math.max(...Object.values(PLACES[level]).map(({ y }) => y)) + HEIGHT + MARGIN })
/** Whether it leads to a state further up in the column. */
export const leadsBack = (level: LevelName, { source, target }: Arrow) => {
  const [from, to] = [PLACES[level][source]!, PLACES[level][target]!]
  return from.x === COLUMN.x && to.x === COLUMN.x && to.y < from.y
}

const GAP = 3 // between the head of an arrow and its state
const RIGHT = COLUMN.x + COLUMN.width
// the lines beside the column, from left to right: past a state, to and from the states beside it, and around everything
const PAST = 400, INNER = 416, FROM_BLOCKED = 428, OUTER = 440, AROUND = 632
const NEXT_BACK = 30, FIRST_BACK = COLUMN.x - 30

/** `arrows`: all of the level, also those that aren't shown now. So a line stays where it is when others appear. */
export function routes(level: LevelName, arrows: Arrow[]): Route[] {
  const back = waysBack(level, arrows)
  return arrows.map(arrow => {
    const points = back.get(arrow) ?? around(level, arrow)
    return { ...arrow, points, line: rounded(points), head: head(points) }
  })
}

const middle = ({ y }: Place) => y + HEIGHT / 2

/** On the left. A longer one goes around the shorter ones, and none is on the same line as another one beside it. */
function waysBack(level: LevelName, arrows: Arrow[]): Map<Arrow, Point[]> {
  const places = PLACES[level]
  const ways = arrows.filter(arrow => leadsBack(level, arrow))
    .map(arrow => ({ arrow, from: middle(places[arrow.source]!), to: middle(places[arrow.target]!), lane: 0 }))
    .sort((one, other) => (one.from - one.to) - (other.from - other.to) || one.from - other.from)
  ways.forEach((way, at) => {
    const beside = ways.slice(0, at).filter(other => other.to < way.from && way.to < other.from).map(({ lane }) => lane)
    while (beside.includes(way.lane)) way.lane += 1
  })
  return new Map(ways.map(({ arrow, from, to, lane }) => {
    const same = ways.filter(other => other.to === to)
    const nth = same.filter(other => other.lane < lane).length
    const end = to + 12 - nth * 24 / Math.max(3, same.length - 1)
    const x = FIRST_BACK - lane * NEXT_BACK
    return [arrow, [[COLUMN.x, from], [x, from], [x, end], [COLUMN.x - GAP, end]]]
  }))
}

function around(level: LevelName, { source, target }: Arrow): Point[] {
  const places = PLACES[level]
  const from = places[source]!, to = places[target]!, blocked = places.blocked!, cancelled = places.cancelled!
  const y = middle(from), end = middle(to)
  const center = from.x + sizeOf(from).width / 2
  if (source === target) { // a small loop on its upper edge
    const x = from.x + sizeOf(from).width - 26
    return [[x - 24, from.y], [x - 24, from.y - 15], [x, from.y - 15], [x, from.y - GAP]]
  }
  if (source === 'blocked') {
    if (target === 'cancelled') return [[center, from.y + HEIGHT], [center, to.y - GAP]]
    if (target === 'done') return [[SIDE.x + SIDE.width, y], [AROUND, y], [AROUND, end + 7], [RIGHT + GAP, end + 7]]
    return [[SIDE.x, y + 7], [FROM_BLOCKED, y + 7], [FROM_BLOCKED, end - 13], [RIGHT + GAP, end - 13]]
  }
  // in an order in which those from one state don't cross each other
  const above = [blocked, cancelled].filter(place => place.y < from.y).length
  if (target === 'blocked') {
    const [start, x] = above === 0 ? [y, OUTER] : [y - 7, INNER]
    return [[RIGHT, start], [x, start], [x, end - 7], [SIDE.x - GAP, end - 7]]
  }
  if (target === 'cancelled') {
    const [start, x] = above === 2 ? [y, OUTER] : [y + 7, INNER]
    return [[RIGHT, start], [x, start], [x, end], [SIDE.x - GAP, end]]
  }
  if (to.y === from.y + ROW) return [[center, from.y + HEIGHT], [center, to.y - GAP]]
  if (target === 'done') {
    const start = y + (above - 1) * 7
    return [[RIGHT, start], [AROUND, start], [AROUND, end], [RIGHT + GAP, end]]
  }
  return [[RIGHT, y + 13], [PAST, y + 13], [PAST, end - 13], [RIGHT + GAP, end - 13]]
}

const RADIUS = 10

/** A line through these points with round corners. */
function rounded(points: Point[]): string {
  const parts = points.map(([x, y], at) => {
    const before = points[at - 1], after = points[at + 1]
    if (!before) return `M${x} ${y}`
    if (!after) return `L${x} ${y}`
    const radius = Math.min(RADIUS, distance(before, [x, y]) / 2, distance([x, y], after) / 2)
    return `L${towards([x, y], before, radius)}Q${x} ${y} ${towards([x, y], after, radius)}`
  })
  return parts.join('')
}

const distance = ([x, y]: Point, [otherX, otherY]: Point) => Math.abs(x - otherX) + Math.abs(y - otherY) // none is oblique
const towards = ([x, y]: Point, [toX, toY]: Point, by: number) => `${x + Math.sign(toX - x) * by} ${y + Math.sign(toY - y) * by}`

function head(points: Point[]): string {
  const [x, y] = points.at(-1)!, [fromX, fromY] = points.at(-2)!
  const [dx, dy] = [Math.sign(x - fromX), Math.sign(y - fromY)]
  return `M${x - 6 * dx - 4 * dy} ${y - 6 * dy - 4 * dx}L${x} ${y}L${x - 6 * dx + 4 * dy} ${y - 6 * dy + 4 * dx}`
}
