import { Badge, Card, Group, Loader, SimpleGrid, Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useHealth, useInfo } from '../api/queries'
import { PageTitle } from '../components/PageTitle'

const CHECKS = ['database', 'redis'] as const

export function HomePage() {
  const { t } = useTranslation()
  const info = useInfo()
  const health = useHealth()

  return (
    <Stack>
      <div>
        <PageTitle>{t('home.title')}</PageTitle>
        <Text c="dimmed">{t('home.welcome')}</Text>
        {info.data && (
          <Text size="sm" c="dimmed" data-testid="app-version">
            {t('home.version', {
              version: info.data.version,
              environment: info.data.environment,
            })}
          </Text>
        )}
      </div>

      <Title order={2} size="h4">
        {t('home.status')}
      </Title>
      {health.isPending ? (
        <Loader size="sm" aria-label={t('home.status')} />
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
          {CHECKS.map((name) => {
            const ok = health.data?.checks?.[name]?.status === 'ok'
            return (
              <Card key={name} withBorder>
                <Group justify="space-between">
                  <Text fw={500}>{t(`home.checks.${name}`)}</Text>
                  <Badge color={ok ? 'green' : 'red'}>{ok ? t('home.ok') : t('home.error')}</Badge>
                </Group>
              </Card>
            )
          })}
        </SimpleGrid>
      )}
    </Stack>
  )
}
