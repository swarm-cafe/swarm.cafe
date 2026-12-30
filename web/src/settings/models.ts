// The models that can be selected, as the files name them.
import type { ProviderOffered } from '../data'
import type { Option, OptionGroup } from '../parts/Select'

/** How somebody's model is set: by a difficulty, or by a provider and its model. */
export interface How { difficulty: string | null, provider: string | null, model: string | null }

/** Such as "Opus · high" for `opus high`. */
export const called = (model: string): string => model.replace(/^./u, first => first.toUpperCase()).replace(/ (\S+)$/, ' · $1')

/** Every model of a provider, with each effort that it has. */
export const modelsOf = ({ models, efforts }: ProviderOffered): string[] =>
  models.flatMap(model => efforts.length > 0 ? efforts.map(effort => `${model} ${effort}`) : [model])

export const key = ({ difficulty, provider, model }: How): string => JSON.stringify([difficulty, provider, model])
export function how(key: string): How {
  const [difficulty, provider, model] = JSON.parse(key) as (string | null)[]
  return { difficulty: difficulty ?? null, provider: provider ?? null, model: model ?? null }
}

/** Those of all providers. `current`: is there too, whatever it is. */
export function choices(offered: ProviderOffered[], current: How, difficulties: { name: string, model: string }[] = []): (Option | OptionGroup)[] {
  const levels: { value: string, label: string }[] = difficulties.map(({ name, model }) => ({ value: key({ difficulty: name, provider: null, model: null }), label: `${called(name)}: ${called(model)}` }))
  const groups: OptionGroup[] = offered.map(its => ({
    label: offered.length > 1 || levels.length > 0 ? called(its.name) : '',
    options: modelsOf(its).map(model => ({ value: key({ difficulty: null, provider: its.name, model }), label: called(model) })),
  }))
  const all: (Option | OptionGroup)[] = groups.flatMap<Option | OptionGroup>(one => one.label ? [one] : one.options)
  if (levels.length > 0) all.unshift({ label: 'By difficulty', options: levels })
  const isThere = [...levels, ...groups.flatMap(({ options }) => options)].some(one => typeof one === 'object' && one.value === key(current))
  const its = current.difficulty ?? current.model
  return its === null || isThere ? all : [{ value: key(current), label: called(its) }, ...all]
}
