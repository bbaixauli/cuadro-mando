import { Alert, Button, Group, Modal, Stack, Text } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconPlayerPlay } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../api/errors'
import type { QueryDetail } from '../../api/savedQueries'
import { isActive, useRunNow, useRuns, useSchedule } from '../../api/schedules'
import { errorMessage } from '../../app/errorMessage'
import { ValueInput } from './QueryParts'
import { fromJson, toJson, type Values } from './queryValues'

interface Props {
  query: QueryDetail
  /** Tras encolar la ejecución (p. ej. para ir al historial). */
  onQueued?: () => void
  /** Hay cambios sin guardar en el editor: se avisa de que se ejecuta lo guardado. */
  unsaved?: boolean
  variant?: string
  /** Texto del botón (por defecto, «Ejecutar»). */
  label?: string
}

/**
 * «Ejecutar»: encola una ejecución de la consulta guardada. Si tiene parámetros pide antes sus
 * valores, con los de la planificación (o los de por defecto) ya rellenos.
 */
export function RunQueryButton({ query, onQueued, unsaved = false, variant, label }: Props) {
  const { t } = useTranslation()
  const runs = useRuns(query.id)
  const run = useRunNow(query.id)
  const [opened, setOpened] = useState(false)
  const parameters = query.parameters.filter((p) => p.name)
  const active = runs.data?.some((s) => isActive(s.status)) ?? false

  const launch = (values?: Record<string, unknown>) =>
    run.mutate(values, {
      onSuccess: () => {
        setOpened(false)
        notifications.show({ color: 'green', message: t('schedule.queued') })
        onQueued?.()
      },
      onError: (error) => {
        if (!opened) notifications.show({ color: 'red', message: errorMessage(error, t) })
      },
    })

  return (
    <>
      <Button
        variant={variant}
        leftSection={<IconPlayerPlay size={16} />}
        onClick={() => {
          run.reset()
          if (parameters.length > 0 || unsaved) setOpened(true)
          else launch()
        }}
        loading={run.isPending && !opened}
        disabled={active}
        title={active ? t('run.active') : undefined}
      >
        {label ?? t('run.button')}
      </Button>
      {opened && (
        <RunDialog
          query={query}
          unsaved={unsaved}
          error={run.error}
          running={run.isPending}
          onRun={launch}
          onClose={() => setOpened(false)}
        />
      )}
    </>
  )
}

interface DialogProps {
  query: QueryDetail
  unsaved: boolean
  error: Error | null
  running: boolean
  onRun: (values: Record<string, unknown>) => void
  onClose: () => void
}

function RunDialog({ query, unsaved, error, running, onRun, onClose }: DialogProps) {
  const { t } = useTranslation()
  const schedule = useSchedule(query.id)
  const parameters = query.parameters.filter((p) => p.name)
  // Lo escrito por el usuario; lo no tocado sale de la planificación o del valor por defecto.
  const [edited, setEdited] = useState<Values>({})
  const planned = schedule.data?.values ?? {}
  const valueOf = (name: string, fallback: unknown) =>
    edited[name] ?? (name in planned ? fromJson(planned[name]) : fromJson(fallback))
  const invalid =
    error instanceof ApiError && error.code === 'invalid_parameter'
      ? (error.detail as { parameter?: string } | null)?.parameter
      : undefined
  const fieldError = invalid && parameters.some((p) => p.name === invalid) ? invalid : undefined

  const submit = () => {
    const json = Object.fromEntries(
      parameters
        .map((p) => [p, valueOf(p.name, p.default)] as const)
        .filter(([, v]) => v !== '')
        .map(([p, v]) => [p.name, toJson(p.type, v)]),
    )
    onRun(json)
  }

  return (
    <Modal opened onClose={onClose} title={t('run.title', { name: query.name })}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <Stack>
          {unsaved && <Alert color="yellow">{t('run.unsaved')}</Alert>}
          {parameters.length > 0 ? (
            <>
              <Text size="sm" c="dimmed">
                {schedule.data ? t('run.fromSchedule') : t('run.fromDefaults')}
              </Text>
              {parameters.map((p) => (
                <ValueInput
                  key={p.name}
                  label={p.label || p.name}
                  type={p.type ?? 'string'}
                  choices={p.choices?.map((c) => fromJson(c.value))}
                  value={valueOf(p.name, p.default)}
                  onChange={(v) => setEdited({ ...edited, [p.name]: v })}
                  required={(p.required ?? true) && p.default == null}
                  error={fieldError === p.name ? (error?.message ?? null) : null}
                />
              ))}
            </>
          ) : (
            <Text size="sm">{t('run.noParameters')}</Text>
          )}
          {error && !fieldError && <Alert color="red">{errorMessage(error, t)}</Alert>}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button
              type="submit"
              leftSection={<IconPlayerPlay size={16} />}
              loading={running}
              disabled={schedule.isPending}
            >
              {t('run.submit')}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  )
}
