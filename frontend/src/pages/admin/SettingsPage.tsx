import {
  ActionIcon,
  Alert,
  Autocomplete,
  Badge,
  Box,
  Button,
  Group,
  Loader,
  Modal,
  NumberInput,
  PasswordInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Tabs,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import {
  IconAlertTriangle,
  IconCheck,
  IconDeviceFloppy,
  IconListSearch,
  IconPlayerPlay,
  IconRestore,
} from '@tabler/icons-react'
import { type ReactNode, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import { ApiError } from '../../api/errors'
import {
  type ServerModels,
  type Setting,
  type SettingsGroup,
  type SettingsGroupName,
  useResetSettings,
  useSaveSettings,
  useServerModels,
  useSettingsQuery,
  useTestLdapDraft,
  useTestLlmDraft,
  useTestMailDraft,
} from '../../api/settings'
import { errorMessage } from '../../app/errorMessage'
import { DiagnosisSteps } from '../../components/DiagnosisSteps'
import { PageTitle } from '../../components/PageTitle'
import { LdapTestOutcome } from './LdapTest'
import { LlmTestOutcome } from './LlmTest'
import {
  EMPTY_DRAFT,
  fieldErrors,
  formatValue,
  isDirty,
  LLM_MODEL_FIELDS,
  resetField,
  sections,
  setValue,
  type SettingsDraft,
  shownValue,
  toChanges,
  undoField,
} from './settingsForm'

type FieldKey = 'settings.fields.auth.session_idle_minutes'
type SectionKey = 'settings.sections.ldap.connection'

/** Administración → Configuración (#98): una pestaña por grupo. */
export function SettingsPage() {
  const { t } = useTranslation()
  const query = useSettingsQuery()
  const [params, setParams] = useSearchParams()
  if (!query.isSuccess) {
    return query.isError ? (
      <Alert color="red">{errorMessage(query.error, t)}</Alert>
    ) : (
      <Loader aria-label={t('common.loading')} />
    )
  }
  const groups = query.data
  const active = groups.some((g) => g.group === params.get('grupo'))
    ? (params.get('grupo') as SettingsGroupName)
    : groups[0]?.group
  return (
    <Stack>
      <PageTitle>{t('settings.title')}</PageTitle>
      <Text c="dimmed" maw={900}>
        {t('settings.intro')}
      </Text>
      <Tabs
        value={active}
        onChange={(value) => value && setParams({ grupo: value }, { replace: true })}
        keepMounted={false}
      >
        <Tabs.List aria-label={t('settings.tabs')}>
          {groups.map((g) => (
            <Tabs.Tab key={g.group} value={g.group}>
              {g.title}
            </Tabs.Tab>
          ))}
        </Tabs.List>
        {groups.map((g) => (
          <Tabs.Panel key={g.group} value={g.group} pt="md">
            <GroupPanel group={g} />
          </Tabs.Panel>
        ))}
      </Tabs>
    </Stack>
  )
}

function GroupPanel({ group }: { group: SettingsGroup }) {
  const { t } = useTranslation()
  const save = useSaveSettings(group.group)
  const reset = useResetSettings(group.group)
  const models = useServerModels()
  const [draft, setDraft] = useState<SettingsDraft>(EMPTY_DRAFT)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [lockOut, setLockOut] = useState<string | null>(null)
  const [resetting, setResetting] = useState(false)
  const [testing, setTesting] = useState(false)
  const dirty = isDirty(draft)
  const testable = group.group === 'ldap' || group.group === 'llm' || group.group === 'mail'

  const update = (next: SettingsDraft, name: string) => {
    setDraft(next)
    if (errors[name]) {
      setErrors((current) =>
        Object.fromEntries(Object.entries(current).filter(([k]) => k !== name)),
      )
    }
  }

  const onError = (error: Error) => {
    if (error instanceof ApiError && error.code === 'invalid_settings') {
      setErrors(fieldErrors(error.detail))
      notifications.show({ color: 'red', message: t('settings.invalid') })
    } else if (error instanceof ApiError && error.code === 'would_lock_out') {
      setLockOut(error.message)
    } else {
      notifications.show({ color: 'red', message: errorMessage(error, t) })
    }
  }

  const submit = (force = false) =>
    save.mutate(
      { ...toChanges(draft), force },
      {
        onSuccess: () => {
          setDraft(EMPTY_DRAFT)
          setErrors({})
          setLockOut(null)
          notifications.show({ color: 'green', message: t('settings.saved') })
        },
        onError,
      },
    )

  const loadModels = () => models.mutate(toChanges(draft))

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <Stack gap="lg">
        {!group.stored && (
          <Alert color="blue" variant="light">
            {t('settings.notStored')}
          </Alert>
        )}
        {sections(group.group, group.fields).map((section) => (
          <Stack key={section.key ?? 'all'} gap="sm">
            {section.key && (
              <Title order={2} size="h4">
                {t(`settings.sections.${group.group}.${section.key}` as SectionKey)}
              </Title>
            )}
            {group.group === 'llm' && section.key === 'models' && (
              <ModelsBar result={models} onLoad={loadModels} />
            )}
            <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg" verticalSpacing="md">
              {section.fields.map((setting) => (
                <SettingField
                  key={setting.name}
                  group={group.group}
                  setting={setting}
                  draft={draft}
                  error={errors[setting.name]}
                  models={
                    group.group === 'llm' && LLM_MODEL_FIELDS.includes(setting.name)
                      ? models.data?.models.map((m) => m.id)
                      : undefined
                  }
                  limits={models.data}
                  onChange={(value) => update(setValue(draft, setting, value), setting.name)}
                  onReset={() => update(resetField(draft, setting.name), setting.name)}
                  onUndo={() => update(undoField(draft, setting.name), setting.name)}
                />
              ))}
            </SimpleGrid>
          </Stack>
        ))}
        <Group
          justify="space-between"
          pos="sticky"
          bottom={0}
          py="sm"
          bg="var(--mantine-color-body)"
          style={{ borderTop: '1px solid var(--mantine-color-default-border)', zIndex: 2 }}
        >
          <Group>
            <Button
              type="submit"
              leftSection={<IconDeviceFloppy size={16} />}
              loading={save.isPending}
              disabled={!dirty}
            >
              {t('settings.save')}
            </Button>
            <Button
              variant="default"
              disabled={!dirty}
              onClick={() => {
                setDraft(EMPTY_DRAFT)
                setErrors({})
              }}
            >
              {t('settings.discard')}
            </Button>
            {testable && (
              <Button
                variant="default"
                leftSection={<IconPlayerPlay size={16} />}
                onClick={() => setTesting(true)}
              >
                {t('settings.test')}
              </Button>
            )}
          </Group>
          <Button
            variant="subtle"
            color="red"
            leftSection={<IconRestore size={16} />}
            onClick={() => setResetting(true)}
          >
            {t('settings.resetGroup')}
          </Button>
        </Group>
      </Stack>

      <Modal
        opened={resetting}
        onClose={() => setResetting(false)}
        title={t('settings.resetGroupTitle', { group: group.title })}
      >
        <Stack>
          <Text>{t('settings.resetGroupText')}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setResetting(false)}>
              {t('settings.cancel')}
            </Button>
            <Button
              color="red"
              loading={reset.isPending}
              onClick={() =>
                reset.mutate(undefined, {
                  onSuccess: () => {
                    setResetting(false)
                    setDraft(EMPTY_DRAFT)
                    setErrors({})
                    notifications.show({ color: 'green', message: t('settings.resetDone') })
                  },
                  onError: (error) => {
                    setResetting(false)
                    onError(error)
                  },
                })
              }
            >
              {t('settings.resetGroupConfirm')}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={lockOut !== null}
        onClose={() => setLockOut(null)}
        title={t('settings.lockOutTitle')}
      >
        <Stack>
          <Alert color="orange" icon={<IconAlertTriangle size={18} />}>
            {lockOut}
          </Alert>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setLockOut(null)}>
              {t('settings.cancel')}
            </Button>
            <Button color="red" loading={save.isPending} onClick={() => submit(true)}>
              {t('settings.lockOutForce')}
            </Button>
          </Group>
        </Stack>
      </Modal>

      {testable && (
        <Modal
          opened={testing}
          onClose={() => setTesting(false)}
          title={t('settings.testTitle', { group: group.title })}
          size="lg"
        >
          {testing &&
            (group.group === 'ldap' ? (
              <LdapDraftTest draft={draft} />
            ) : group.group === 'mail' ? (
              <MailDraftTest draft={draft} />
            ) : (
              <LlmDraftTest draft={draft} />
            ))}
        </Modal>
      )}
    </form>
  )
}

function ModelsBar({
  result,
  onLoad,
}: {
  result: ReturnType<typeof useServerModels>
  onLoad: () => void
}) {
  const { t } = useTranslation()
  const data = result.data
  let status: ReactNode = null
  if (result.isError) {
    status = (
      <Text size="sm" c="red" role="alert">
        {t('settings.models.failed', { error: errorMessage(result.error, t) })}
      </Text>
    )
  } else if (data?.error) {
    status = (
      <Text size="sm" c="red" role="alert">
        {t('settings.models.failed', { error: data.error })} {data.hint}
      </Text>
    )
  } else if (data) {
    status = (
      <Text size="sm" c="dimmed" component="output">
        {data.models.length
          ? t('settings.models.loaded', { count: data.models.length })
          : t('settings.models.none')}
      </Text>
    )
  }
  return (
    <Group gap="sm">
      <Button
        variant="light"
        size="xs"
        leftSection={<IconListSearch size={16} />}
        loading={result.isPending}
        onClick={onLoad}
      >
        {data ? t('settings.models.reload') : t('settings.models.load')}
      </Button>
      {status}
    </Group>
  )
}

interface FieldProps {
  group: SettingsGroupName
  setting: Setting
  draft: SettingsDraft
  error: string | undefined
  models: string[] | undefined
  limits: ServerModels | undefined
  onChange: (value: unknown) => void
  onReset: () => void
  onUndo: () => void
}

function SettingField(props: FieldProps) {
  const { t } = useTranslation()
  const { group, setting, draft, onReset, onUndo } = props
  const label = t(`settings.fields.${group}.${setting.name}` as FieldKey, {
    defaultValue: setting.name,
  })
  const pendingReset = draft.reset.includes(setting.name)
  const words = { yes: t('settings.yes'), no: t('settings.no'), none: t('settings.none') }
  const help = (
    <>
      {setting.description}
      {!setting.secret && (
        <>
          <br />
          {t('settings.defaultValue', { value: formatValue(setting.default, words) })}
        </>
      )}
    </>
  )
  const wide = setting.spec.multiline
  return (
    <Box style={wide ? { gridColumn: '1 / -1' } : undefined}>
      <Stack gap={4}>
        <FieldInput {...props} label={label} help={help} />
        <Group gap="xs" wrap="nowrap">
          <Tooltip label={t(`settings.sourceHelp.${setting.source}`)} withArrow>
            <Badge
              size="sm"
              variant="light"
              color={setting.source === 'admin' ? 'blue' : 'gray'}
              tt="none"
            >
              {t(`settings.source.${setting.source}`)}
            </Badge>
          </Tooltip>
          <Text size="xs" c="dimmed" ff="monospace">
            {setting.env_var}
          </Text>
          {pendingReset ? (
            <Text size="xs" c="orange.8">
              {t('settings.pendingReset')}{' '}
              <Button variant="subtle" size="compact-xs" onClick={onUndo}>
                {t('settings.undoReset')}
              </Button>
            </Text>
          ) : (
            setting.source !== 'default' && (
              <Tooltip label={t('settings.resetField', { field: label })} withArrow>
                <ActionIcon
                  variant="subtle"
                  size="sm"
                  color="gray"
                  aria-label={t('settings.resetField', { field: label })}
                  onClick={onReset}
                >
                  <IconRestore size={14} />
                </ActionIcon>
              </Tooltip>
            )
          )}
        </Group>
        {setting.env_ignored && (
          <Text size="xs" c="orange.8">
            {t('settings.envIgnored', { variable: setting.env_var })}
          </Text>
        )}
      </Stack>
    </Box>
  )
}

function FieldInput({
  setting,
  draft,
  error,
  models,
  limits,
  onChange,
  onUndo,
  label,
  help,
}: FieldProps & { label: string; help: ReactNode }) {
  const { t } = useTranslation()
  const { spec } = setting
  const value = shownValue(setting, draft)
  const common = { label, description: help, error }

  if (spec.kind === 'secret') {
    const typed = typeof draft.values[setting.name] === 'string'
    const cleared = setting.name in draft.values && draft.values[setting.name] === null
    return (
      <Stack gap={4}>
        <PasswordInput
          {...common}
          description={
            <>
              {setting.description} {t('settings.secretHelp')}
            </>
          }
          autoComplete="new-password"
          placeholder={
            setting.is_set && !cleared ? t('settings.secretSet') : t('settings.secretUnset')
          }
          value={typed ? (draft.values[setting.name] as string) : ''}
          onChange={(e) => (e.currentTarget.value ? onChange(e.currentTarget.value) : onUndo())}
        />
        {setting.is_set && !cleared && !typed && (
          <Button
            variant="subtle"
            color="red"
            size="compact-xs"
            w="fit-content"
            onClick={() => onChange(null)}
          >
            {t('settings.secretClear')}
          </Button>
        )}
        {cleared && (
          <Text size="xs" c="orange.8">
            {t('settings.secretCleared')}
          </Text>
        )}
      </Stack>
    )
  }
  if (spec.kind === 'boolean') {
    return (
      <Switch
        {...common}
        checked={Boolean(value)}
        onChange={(e) => onChange(e.currentTarget.checked)}
      />
    )
  }
  if (spec.kind === 'integer' || spec.kind === 'number') {
    return (
      <NumberInput
        {...common}
        value={typeof value === 'number' ? value : ''}
        min={spec.minimum ?? undefined}
        max={spec.maximum ?? undefined}
        allowDecimal={spec.kind === 'number'}
        thousandSeparator="."
        decimalSeparator=","
        onChange={(v) => {
          if (v === '') onChange(spec.nullable ? null : setting.default)
          else onChange(typeof v === 'number' ? v : Number(v))
        }}
      />
    )
  }
  if (spec.kind === 'choice') {
    return (
      <Select
        {...common}
        data={spec.options ?? []}
        value={typeof value === 'string' ? value : null}
        clearable={spec.nullable}
        allowDeselect={spec.nullable}
        onChange={(v) => onChange(v)}
      />
    )
  }
  if (spec.kind === 'list') {
    return (
      <TagsInput
        {...common}
        value={Array.isArray(value) ? value.map(String) : []}
        placeholder={t('settings.listPlaceholder')}
        onChange={(v) => onChange(v)}
      />
    )
  }
  const text = typeof value === 'string' ? value : ''
  const changeText = (v: string) => onChange(v.trim() === '' && spec.nullable ? null : v)
  if (models) {
    const byId = new Map(limits?.models.map((m) => [m.id, m]))
    return (
      <Autocomplete
        {...common}
        data={models}
        value={text}
        onChange={changeText}
        limit={50}
        renderOption={({ option }) => {
          const info = byId.get(option.value)
          return (
            <Stack gap={0}>
              <Text size="sm">{option.value}</Text>
              {info && (info.max_input_tokens || info.max_output_tokens) && (
                <Text size="xs" c="dimmed">
                  {t('settings.models.limits', {
                    input: info.max_input_tokens?.toLocaleString('es-ES') ?? '—',
                    output: info.max_output_tokens?.toLocaleString('es-ES') ?? '—',
                  })}
                </Text>
              )}
            </Stack>
          )
        }}
      />
    )
  }
  if (spec.multiline) {
    return (
      <Textarea
        {...common}
        value={text}
        autosize
        minRows={3}
        maxRows={12}
        styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
        onChange={(e) => changeText(e.currentTarget.value)}
      />
    )
  }
  return <TextInput {...common} value={text} onChange={(e) => changeText(e.currentTarget.value)} />
}

function LdapDraftTest({ draft }: { draft: SettingsDraft }) {
  const { t } = useTranslation()
  const test = useTestLdapDraft()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        e.stopPropagation()
        test.mutate({
          ...toChanges(draft),
          username: username.trim() || null,
          password: password || null,
        })
      }}
    >
      <Stack>
        <Text size="sm" c="dimmed">
          {t('settings.testIntro')} {t('ldapTest.intro')}
        </Text>
        <Group grow align="start">
          <TextInput
            label={t('ldapTest.username')}
            description={t('ldapTest.usernameHelp')}
            autoComplete="off"
            value={username}
            onChange={(e) => setUsername(e.currentTarget.value)}
          />
          <PasswordInput
            label={t('ldapTest.password')}
            description={t('ldapTest.passwordHelp')}
            autoComplete="new-password"
            disabled={!username.trim()}
            value={password}
            onChange={(e) => setPassword(e.currentTarget.value)}
          />
        </Group>
        {test.isError && (
          <Alert color="red" role="alert">
            {errorMessage(test.error, t)}
          </Alert>
        )}
        {test.data && <LdapTestOutcome result={test.data} />}
        <Group justify="flex-end">
          <Button type="submit" loading={test.isPending}>
            {t('ldapTest.run')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}

function MailDraftTest({ draft }: { draft: SettingsDraft }) {
  const { t } = useTranslation()
  const test = useTestMailDraft()
  const [to, setTo] = useState('')
  const result = test.data
  const warned = result?.steps.some((s) => s.status === 'warning')
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        e.stopPropagation()
        test.mutate({ ...toChanges(draft), to: to.trim() || null })
      }}
    >
      <Stack>
        <Text size="sm" c="dimmed">
          {t('settings.testIntro')} {t('settings.mailTest.intro')}
        </Text>
        <TextInput
          type="email"
          label={t('settings.mailTest.to')}
          description={t('settings.mailTest.toHelp')}
          autoComplete="off"
          value={to}
          onChange={(e) => setTo(e.currentTarget.value)}
        />
        {test.isError && (
          <Alert color="red" role="alert">
            {errorMessage(test.error, t)}
          </Alert>
        )}
        {result &&
          (result.ok ? (
            <Alert
              color={warned ? 'orange' : 'green'}
              icon={<IconCheck size={18} />}
              title={t(warned ? 'settings.mailTest.warnings' : 'settings.mailTest.ok')}
            >
              {t('settings.mailTest.duration', { ms: result.duration_ms })}
            </Alert>
          ) : (
            <Alert
              color="red"
              icon={<IconAlertTriangle size={18} />}
              title={t('settings.mailTest.failed')}
              role="alert"
            >
              {result.steps.find((s) => s.status === 'failed')?.message}
            </Alert>
          ))}
        {result && <DiagnosisSteps steps={result.steps} />}
        <Group justify="flex-end">
          <Button type="submit" leftSection={<IconPlayerPlay size={16} />} loading={test.isPending}>
            {t('ldapTest.run')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}

function LlmDraftTest({ draft }: { draft: SettingsDraft }) {
  const { t } = useTranslation()
  const test = useTestLlmDraft()
  return (
    <Stack>
      <Text size="sm" c="dimmed">
        {t('settings.testIntro')}
      </Text>
      {test.isPending && <Text>{t('llm.testing')}</Text>}
      {test.isError && (
        <Alert color="red" role="alert">
          {errorMessage(test.error, t)}
        </Alert>
      )}
      {test.data && <LlmTestOutcome result={test.data} />}
      <Group justify="flex-end">
        <Button
          leftSection={<IconPlayerPlay size={16} />}
          loading={test.isPending}
          onClick={() => test.mutate(toChanges(draft))}
        >
          {t('ldapTest.run')}
        </Button>
      </Group>
    </Stack>
  )
}
