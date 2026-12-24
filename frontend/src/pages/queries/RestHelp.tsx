import { Button, Card, Code, List, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** Petición de ejemplo para una consulta nueva sobre una fuente REST. */
export const REST_TEMPLATE = `{
  "method": "GET",
  "path": "recurso",
  "query": {},
  "format": "json",
  "records_path": "data",
  "pagination": { "type": "none" }
}
`

/** Ayuda junto al editor cuando la conexión es una fuente REST (en lugar del explorador). */
export function RestHelp({ readOnly, onTemplate }: { readOnly: boolean; onTemplate: () => void }) {
  const { t } = useTranslation()
  const fields: [string, string][] = [
    ['path', t('queries.rest.fields.path')],
    ['query', t('queries.rest.fields.query')],
    ['format', t('queries.rest.fields.format')],
    ['records_path', t('queries.rest.fields.recordsPath')],
    ['columns', t('queries.rest.fields.columns')],
    ['pagination', t('queries.rest.fields.pagination')],
  ]
  return (
    <Card withBorder padding="xs">
      <Text size="sm" fw={500} mb="xs">
        {t('queries.rest.title')}
      </Text>
      <List size="xs" spacing={4}>
        {fields.map(([key, text]) => (
          <List.Item key={key}>
            <Code>{key}</Code> {text}
          </List.Item>
        ))}
      </List>
      <Text size="xs" c="dimmed" mt="xs">
        {t('queries.rest.parameters')}
      </Text>
      {!readOnly && (
        <Button size="xs" variant="light" mt="sm" onClick={onTemplate}>
          {t('queries.rest.template')}
        </Button>
      )}
    </Card>
  )
}
