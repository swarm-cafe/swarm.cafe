// What you do on a page goes to the swarm through here (writes.py).
import type { AddGiven, Added, AddRepositoryGiven, BranchesFound, Hits, Saved, ScriptGiven, SetGiven, Suggestions } from '../data'

export type Answer = Record<string, unknown>

/** The swarm didn't take it. The message says why. */
export class Refused extends Error {
  /** what is wrong with it, when it's one field */
  readonly field: string | null
  /** 400: it's wrong, and stays so. 409: it can't be done now, such as while the swarm is starting */
  readonly status: number

  constructor(why: string, field: string | null, status: number) {
    super(why)
    this.field = field
    this.status = status
  }
}

/** Why it wasn't taken, as a sentence for you. An address at its start stays as it is. */
export const reason = (error: unknown): string =>
  error instanceof Refused ? sentence(error.message) : 'The swarm doesn\'t answer'
export const sentence = (why: string): string => why.replace(/^\p{Ll}(?=[\p{L}']*(?:[\s,]|$))/u, first => first.toUpperCase())

const SAVES = 30_000 // milliseconds. A broken tunnel can swallow a request without an error
/** So long the swarm can wait for remotes: 30 seconds for each thing that it asks one. */
const LOOKS = 90_000
const TRIES = 150_000 // for each repository

/** Gives back the answer once it's saved. Throws `Refused`, or another error when the swarm can't be reached. */
export async function write(what: string, given: object, patience = SAVES): Promise<Answer> {
  return answered(await fetch(`/api/${what}`, {
    method: 'POST',
    body: JSON.stringify(given),
    signal: AbortSignal.timeout(patience),
  }))
}

/** Those of a repository that you want to add. Fails with the reason why it can't be used. */
export const branches = async (address: string): Promise<BranchesFound> => await write('branches', { address }, LOOKS) as unknown as BranchesFound

/** Another project. It's imported afterwards. */
export const add = async (given: AddGiven): Promise<Added> => await write('add', given, TRIES * given.repositories.length) as unknown as Added

/** More repositories for a project that is there. They're imported afterwards. */
export const addRepository = async (given: AddRepositoryGiven): Promise<Added> => await write('add_repository', given, TRIES * given.repositories.length) as unknown as Added

/** One setting. */
export const set = async (given: SetGiven): Promise<Saved> => await write('set', given) as unknown as Saved
export const setScript = async (given: ScriptGiven): Promise<Saved> => await write('script', given) as unknown as Saved
/** Null: no backup any more. */
export const backUp = (address: string | null): Promise<Answer> => write('backup', { address }, LOOKS)

/** The tickets for what is typed after a `#`. */
export async function suggestions(project: string, typed: string, signal: AbortSignal): Promise<Suggestions> {
  return await answered(await fetch(`/api/suggestions?${new URLSearchParams({ project, typed })}`, { signal })) as unknown as Suggestions
}

/** Messages and tickets with these words. `project`: only there and in #help. Null: everywhere. */
export async function search(words: string, project: string | null, signal: AbortSignal): Promise<Hits> {
  return await answered(await fetch(`/api/search?${new URLSearchParams({ words, ...project !== null && { project } })}`, { signal })) as unknown as Hits
}

async function answered(response: Response): Promise<Answer> {
  const answer = await response.json().catch(() => null) as Answer | null
  if (response.ok && answer) return answer
  if (typeof answer?.error === 'string') throw new Refused(answer.error, typeof answer.field === 'string' ? answer.field : null, response.status)
  throw new Error(`The swarm answered with ${response.status}`)
}
