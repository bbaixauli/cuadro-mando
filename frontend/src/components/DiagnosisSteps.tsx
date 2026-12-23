import { Badge, Group, Stack, Text, ThemeIcon } from '@mantine/core'
import {
  IconAlertTriangle,
  IconCheck,
  IconPlayerSkipForward,
  IconX,
  type Icon,
} from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import type { DiagnosisStep } from '../api/connections'

type Status = DiagnosisStep['status']

const LOOK: Record<Status, { color: string; icon: Icon }> = {
  ok: { color: 'green', icon: IconCheck },
  warning: { color: 'orange', icon: IconAlertTriangle },
  failed: { color: 'red', icon: IconX },
  skipped: { color: 'gray', icon: IconPlayerSkipForward },
}

/** Pasos de un diagnóstico (DNS, TCP, TLS, motor, autenticación…) con su resultado y pista. */
export function DiagnosisSteps({ steps }: { steps: DiagnosisStep[] }) {
  const { t } = useTranslation()
  if (steps.length === 0) return null
  return (
    <Stack gap="xs" component="ol" p={0} m={0} style={{ listStyle: 'none' }}>
      {steps.map((step) => {
        const { color, icon: StatusIcon } = LOOK[step.status]
        const status = t(`diagnosis.status.${step.status}`)
        return (
          <Group
            key={step.key}
            component="li"
            gap="sm"
            wrap="nowrap"
            align="flex-start"
            data-step={step.key}
            data-status={step.status}
          >
            <ThemeIcon color={color} variant="light" size="md" radius="xl" aria-hidden>
              <StatusIcon size={16} />
            </ThemeIcon>
            <Stack gap={2} style={{ flex: 1, minWidth: 0 }}>
              <Group gap="xs" wrap="wrap">
                <Text size="sm" fw={600}>
                  {step.title}
                </Text>
                <Text size="xs" c="dimmed">
                  {status}
                  {step.status !== 'skipped' && ` · ${step.duration_ms} ms`}
                </Text>
                {step.code && (
                  <Badge size="xs" variant="outline" color="gray">
                    {step.code}
                  </Badge>
                )}
              </Group>
              <Text size="sm" style={{ wordBreak: 'break-word' }}>
                {step.message}
              </Text>
              {step.hint && (
                <Text size="xs" c="dimmed" style={{ whiteSpace: 'pre-line' }}>
                  {step.hint}
                </Text>
              )}
            </Stack>
          </Group>
        )
      })}
    </Stack>
  )
}
