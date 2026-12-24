/** «Nombre: valor» por línea ↔ objeto de cabeceras. */
export function parseHeaders(text: string): Record<string, string> {
  return Object.fromEntries(
    text
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const i = line.indexOf(':')
        return i < 0 ? [line, ''] : [line.slice(0, i).trim(), line.slice(i + 1).trim()]
      }),
  )
}

export function formatHeaders(headers: Record<string, string> | undefined): string {
  return Object.entries(headers ?? {})
    .map(([k, v]) => `${k}: ${v}`)
    .join('\n')
}
