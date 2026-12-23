import { Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { TokensPanel } from '../components/TokensPanel'

export function TokensPage() {
  const { t } = useTranslation()
  return (
    <Stack>
      <Title order={2}>{t('tokens.title')}</Title>
      <Text c="dimmed">{t('tokens.intro')}</Text>
      <TokensPanel owner="me" />
    </Stack>
  )
}
