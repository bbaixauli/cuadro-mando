import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { TokensPanel } from '../components/TokensPanel'
import { PageTitle } from '../components/PageTitle'

export function TokensPage() {
  const { t } = useTranslation()
  return (
    <Stack>
      <PageTitle>{t('tokens.title')}</PageTitle>
      <Text c="dimmed">{t('tokens.intro')}</Text>
      <TokensPanel owner="me" />
    </Stack>
  )
}
