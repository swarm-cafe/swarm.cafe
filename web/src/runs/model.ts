/** Such as "Opus, high effort". Null: nobody knows it. */
export const modelNamed = ({ model, effort }: { model: string | null, effort: string | null }): string | null =>
  model && model.replace(/^./u, first => first.toUpperCase()) + (effort ? `, ${effort} effort` : '')
