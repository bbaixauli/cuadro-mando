import { Title, type TitleProps } from '@mantine/core'
import { useDocumentTitle } from '../app/documentTitle'

/**
 * Título de la página: el único `<h1>` de cada pantalla, que también da nombre a la pestaña del
 * navegador.
 */
export function PageTitle({
  children,
  ...props
}: Omit<TitleProps, 'order' | 'children'> & {
  children: string
}) {
  useDocumentTitle(children)
  return (
    <Title order={1} {...props}>
      {children}
    </Title>
  )
}
