import { Anchor, Typography } from '@mantine/core'
import Markdown, { type Components } from 'react-markdown'

/** Los enlaces se abren aparte y sin acceso a esta ventana. */
const components: Components = {
  a: ({ href, children }) => (
    <Anchor href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </Anchor>
  ),
}

/**
 * Texto en Markdown. react-markdown no interpreta HTML incrustado (se muestra como texto), así que
 * el contenido de un cuadro de mando no puede inyectar scripts ni estilos.
 */
export function MarkdownText({ text }: { text: string }) {
  return (
    <Typography fz="sm">
      <Markdown components={components}>{text}</Markdown>
    </Typography>
  )
}
