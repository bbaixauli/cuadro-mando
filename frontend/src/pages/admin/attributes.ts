/** Atributos de usuario como texto: una línea por atributo, «nombre=valor1, valor2». */
export function formatAttributes(attributes: Record<string, string[]> | null | undefined) {
  return Object.entries(attributes ?? {})
    .map(([name, values]) => `${name}=${values.join(', ')}`)
    .join('\n')
}

export function parseAttributes(text: string): Record<string, string[]> {
  const result: Record<string, string[]> = {}
  for (const line of text.split('\n')) {
    const [name, ...rest] = line.split('=')
    const key = name?.trim()
    if (!key) continue
    result[key] = rest
      .join('=')
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean)
  }
  return result
}
