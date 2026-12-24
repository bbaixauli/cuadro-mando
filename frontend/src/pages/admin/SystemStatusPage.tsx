import {
  Accordion,
  Alert,
  Button,
  Group,
  Loader,
  Stack,
  Text,
  ThemeIcon,
  Title,
} from '@mantine/core'
import {
  IconAlertTriangle,
  IconCheck,
  IconMinus,
  IconRefresh,
  IconX,
  type Icon,
} from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { type SystemSection, useSystemStatus } from '../../api/system'
import { errorMessage } from '../../app/errorMessage'
import { DiagnosisSteps } from '../../components/DiagnosisSteps'
import { PageTitle } from '../../components/PageTitle'

const LOOK: Record<SystemSection['status'], { color: string; icon: Icon }> = {
  ok: { color: 'green', icon: IconCheck },
  warning: { color: 'orange', icon: IconAlertTriangle },
  failed: { color: 'red', icon: IconX },
  skipped: { color: 'gray', icon: IconMinus },
}
const GROUPS: SystemSection['group'][] = ['app', 'integrations', 'sources', 'targets']

/** Resumen de un apartado: el primer paso con problemas o «Correcto». */
function summary(section: SystemSection, ok: string): string {
  if (section.disabled) return section.disabled
  const problem =
    section.steps.find((s) => s.status === 'failed') ??
    section.steps.find((s) => s.status === 'warning')
  if (!problem) return ok
  return problem.status === 'warning' && problem.hint ? problem.hint : problem.message
}

export function SystemStatusPage() {
  const { t, i18n } = useTranslation()
  const status = useSystemStatus()
  const data = status.data
  const counts = { failed: 0, warning: 0 }
  for (const s of data?.sections ?? []) {
    if (s.status === 'failed') counts.failed += 1
    if (s.status === 'warning') counts.warning += 1
  }
  return (
    <Stack>
      <Group justify="space-between">
        <PageTitle>{t('system.title')}</PageTitle>
        <Button
          variant="default"
          leftSection={<IconRefresh size={16} />}
          loading={status.isFetching}
          onClick={() => void status.refetch()}
        >
          {t('system.recheck')}
        </Button>
      </Group>
      <Text c="dimmed" size="sm">
        {t('system.intro')}
      </Text>
      {status.isPending && (
        <Group gap="xs">
          <Loader size="sm" />
          <Text>{t('system.checking')}</Text>
        </Group>
      )}
      {status.isError && (
        <Alert color="red" role="alert">
          {errorMessage(status.error, t)}
        </Alert>
      )}
      {data && (
        <>
          <Alert
            color={counts.failed ? 'red' : counts.warning ? 'orange' : 'green'}
            title={
              counts.failed
                ? t('system.failed', { count: counts.failed })
                : counts.warning
                  ? t('system.warnings', { count: counts.warning })
                  : t('system.ok')
            }
          >
            {t('system.checkedAt', {
              when: new Date(data.checked_at).toLocaleString(i18n.language),
              ms: data.duration_ms,
            })}
          </Alert>
          {GROUPS.map((group) => {
            const sections = data.sections.filter((s) => s.group === group)
            if (sections.length === 0 && group !== 'sources') return null
            return (
              <Stack key={group} gap="xs">
                <Title order={2} size="h3">
                  {t(`system.groups.${group}`)}
                </Title>
                {sections.length === 0 ? (
                  <Text c="dimmed" size="sm">
                    {t('system.noSources')}
                  </Text>
                ) : (
                  <Accordion
                    multiple
                    variant="separated"
                    defaultValue={sections.filter((s) => s.status === 'failed').map((s) => s.key)}
                  >
                    {sections.map((section) => (
                      <SectionItem key={section.key} section={section} />
                    ))}
                  </Accordion>
                )}
              </Stack>
            )
          })}
        </>
      )}
    </Stack>
  )
}

function SectionItem({ section }: { section: SystemSection }) {
  const { t } = useTranslation()
  const { color, icon: StatusIcon } = LOOK[section.status]
  return (
    <Accordion.Item value={section.key} data-section={section.key} data-status={section.status}>
      <Accordion.Control disabled={section.steps.length === 0}>
        <Group wrap="nowrap" gap="sm">
          <ThemeIcon color={color} variant="light" radius="xl" aria-hidden>
            <StatusIcon size={16} />
          </ThemeIcon>
          <Stack gap={0} style={{ minWidth: 0 }}>
            <Group gap="xs">
              <Text fw={600}>{section.title}</Text>
              <Text size="xs" c="dimmed">
                {t(`system.status.${section.status}`)}
              </Text>
            </Group>
            <Text size="sm" c="dimmed" lineClamp={2}>
              {summary(section, t('system.sectionOk'))}
            </Text>
          </Stack>
        </Group>
      </Accordion.Control>
      <Accordion.Panel>
        <DiagnosisSteps steps={section.steps} />
      </Accordion.Panel>
    </Accordion.Item>
  )
}
