import {
  ActionIcon,
  Alert,
  Autocomplete,
  Badge,
  Box,
  Button,
  Card,
  ColorInput,
  FileButton,
  Grid,
  Group,
  Loader,
  Modal,
  NumberInput,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core'
import { useForm, type UseFormReturnType } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import {
  IconAlertTriangle,
  IconCheck,
  IconDeviceFloppy,
  IconDownload,
  IconRestore,
  IconTrash,
  IconUpload,
} from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router'
import {
  type Appearance,
  type AppearanceSettings,
  exportAppearance,
  type ImageKind,
  imageUrl,
  useAppearanceQuery,
  useDeleteImage,
  useImportAppearance,
  useResetAppearance,
  useSaveAppearance,
  useUploadImage,
} from '../../api/appearance'
import { ApiError } from '../../api/errors'
import { errorMessage } from '../../app/errorMessage'
import { textOnFill } from '../../app/contrast'
import { PageTitle } from '../../components/PageTitle'
import { HomeSettingsPanel } from './HomeSettingsPanel'
import {
  cleanSettings,
  type ContrastCheck,
  contrastChecks,
  contrastProblems,
  FONT_PRESETS,
  isHex,
  MONO_PRESETS,
  parseImport,
  type Scheme,
  tokenCheck,
  TOKENS,
  toSettings,
} from './appearanceForm'

const IMAGES: ImageKind[] = ['logo_light', 'logo_dark', 'favicon']
const ratio = (value: number) => value.toLocaleString('es-ES', { maximumFractionDigits: 2 })

/** Administración → Apariencia (#96). */
export function AppearancePage() {
  const { t } = useTranslation()
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = searchParams.get('pestana') === 'inicio' ? 'home' : 'appearance'
  return (
    <Stack>
      <PageTitle>{t('appearance.title')}</PageTitle>
      <Tabs
        value={tab}
        onChange={(value) => setSearchParams(value === 'home' ? { pestana: 'inicio' } : {})}
        keepMounted={false}
      >
        <Tabs.List>
          <Tabs.Tab value="appearance">{t('appearance.tabs.appearance')}</Tabs.Tab>
          <Tabs.Tab value="home">{t('appearance.tabs.home')}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="appearance" pt="md">
          <AppearanceTab />
        </Tabs.Panel>
        <Tabs.Panel value="home" pt="md">
          <HomeSettingsPanel />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  )
}

function AppearanceTab() {
  const { t } = useTranslation()
  const query = useAppearanceQuery()
  if (!query.isSuccess || query.isPlaceholderData) {
    return query.isError ? (
      <Alert color="red">{errorMessage(query.error, t)}</Alert>
    ) : (
      <Loader aria-label={t('common.loading')} />
    )
  }
  return <AppearanceForm appearance={query.data} />
}

function AppearanceForm({ appearance }: { appearance: Appearance }) {
  const { t } = useTranslation()
  const save = useSaveAppearance()
  const reset = useResetAppearance()
  const importer = useImportAppearance()
  const [scheme, setScheme] = useState<Scheme>('light')
  const [resetting, setResetting] = useState(false)
  const [serverProblems, setServerProblems] = useState<ContrastCheck[]>([])
  const form = useForm<AppearanceSettings>({
    initialValues: toSettings(appearance),
    validate: {
      app_name: (v) => (v?.trim() ? null : t('appearance.required')),
    },
  })
  const values = form.getValues()
  const problems = contrastProblems(values)

  const load = (next: Appearance) => {
    form.setValues(toSettings(next))
    form.resetDirty(toSettings(next))
    setServerProblems([])
  }

  const onError = (error: Error) => {
    if (error instanceof ApiError && error.code === 'insufficient_contrast') {
      setServerProblems(error.detail as ContrastCheck[])
    }
    notifications.show({ color: 'red', message: errorMessage(error, t) })
  }

  const submit = form.onSubmit((v) =>
    save.mutate(cleanSettings(v), {
      onSuccess: (saved) => {
        load(saved)
        notifications.show({ color: 'green', message: t('appearance.saved') })
      },
      onError,
    }),
  )

  const download = async () => {
    const data = await exportAppearance()
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
    )
    const link = document.createElement('a')
    link.href = url
    link.download = 'apariencia.json'
    link.click()
    URL.revokeObjectURL(url)
  }

  const upload = async (file: File | null) => {
    if (!file) return
    let body
    try {
      body = parseImport(await file.text())
    } catch {
      notifications.show({ color: 'red', message: t('appearance.importInvalid') })
      return
    }
    importer.mutate(body, {
      onSuccess: (imported) => {
        load(imported)
        notifications.show({ color: 'green', message: t('appearance.imported') })
      },
      onError,
    })
  }

  return (
    <form onSubmit={submit}>
      <Stack>
        <Group justify="flex-end">
          <Group gap="xs">
            <Button variant="default" leftSection={<IconDownload size={16} />} onClick={download}>
              {t('appearance.export')}
            </Button>
            <FileButton onChange={upload} accept="application/json,.json">
              {(props) => (
                <Button
                  variant="default"
                  leftSection={<IconUpload size={16} />}
                  loading={importer.isPending}
                  {...props}
                >
                  {t('appearance.import')}
                </Button>
              )}
            </FileButton>
            <Button
              variant="default"
              leftSection={<IconRestore size={16} />}
              onClick={() => setResetting(true)}
            >
              {t('appearance.reset')}
            </Button>
            <Button
              type="submit"
              leftSection={<IconDeviceFloppy size={16} />}
              loading={save.isPending}
            >
              {t('common.save')}
            </Button>
          </Group>
        </Group>
        <Text c="dimmed">{t('appearance.intro')}</Text>

        <Grid>
          <Grid.Col span={{ base: 12, lg: 8 }}>
            <Stack>
              <Section title={t('appearance.sections.identity')}>
                <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <TextInput
                    label={t('appearance.fields.app_name')}
                    required
                    maxLength={60}
                    {...form.getInputProps('app_name')}
                  />
                  <TextInput
                    label={t('appearance.fields.organization')}
                    description={t('appearance.help.organization')}
                    maxLength={200}
                    {...form.getInputProps('organization')}
                    value={values.organization ?? ''}
                  />
                </SimpleGrid>
                <TextInput
                  label={t('appearance.fields.subtitle')}
                  maxLength={200}
                  {...form.getInputProps('subtitle')}
                  value={values.subtitle ?? ''}
                />
                <SimpleGrid cols={{ base: 1, sm: 3 }}>
                  {IMAGES.map((kind) => (
                    <ImageField key={kind} kind={kind} appearance={appearance} />
                  ))}
                </SimpleGrid>
              </Section>

              <Section title={t('appearance.sections.colors')}>
                <Group justify="space-between">
                  <SegmentedControl
                    value={scheme}
                    onChange={(v) => setScheme(v as Scheme)}
                    data={[
                      { value: 'light', label: t('appearance.schemes.light') },
                      { value: 'dark', label: t('appearance.schemes.dark') },
                    ]}
                  />
                  <Text size="sm" c="dimmed">
                    {t('appearance.help.contrast')}
                  </Text>
                </Group>
                <ContrastSummary problems={serverProblems.length ? serverProblems : problems} />
                <ColorFields form={form} scheme={scheme} values={values} />
              </Section>

              <Section title={t('appearance.sections.typography')}>
                <Autocomplete
                  label={t('appearance.fields.font_family')}
                  description={t('appearance.help.fonts')}
                  data={FONT_PRESETS}
                  {...form.getInputProps('font_family')}
                />
                <Autocomplete
                  label={t('appearance.fields.font_family_mono')}
                  data={MONO_PRESETS}
                  {...form.getInputProps('font_family_mono')}
                />
              </Section>

              <Section title={t('appearance.sections.layout')}>
                <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  <Box>
                    <Text size="sm" fw={500} mb={4} id="cm-header-label">
                      {t('appearance.fields.header')}
                    </Text>
                    <SegmentedControl
                      aria-labelledby="cm-header-label"
                      fullWidth
                      data={[
                        { value: 'light', label: t('appearance.headers.light') },
                        { value: 'brand', label: t('appearance.headers.brand') },
                      ]}
                      {...form.getInputProps('header')}
                    />
                  </Box>
                  <Select
                    label={t('appearance.fields.color_scheme')}
                    allowDeselect={false}
                    data={[
                      { value: 'auto', label: t('appearance.colorSchemes.auto') },
                      { value: 'light', label: t('appearance.colorSchemes.light') },
                    ]}
                    {...form.getInputProps('color_scheme')}
                  />
                  <NumberInput
                    label={t('appearance.fields.radius_controls')}
                    min={0}
                    max={16}
                    suffix=" px"
                    {...form.getInputProps('radius.controls')}
                  />
                  <NumberInput
                    label={t('appearance.fields.radius_cards')}
                    min={0}
                    max={24}
                    suffix=" px"
                    {...form.getInputProps('radius.cards')}
                  />
                </SimpleGrid>
              </Section>

              <Section title={t('appearance.sections.footer')}>
                <SimpleGrid cols={{ base: 1, sm: 2 }}>
                  {(['unit', 'accessibility_url', 'support_text', 'support_url'] as const).map(
                    (field) => (
                      <TextInput
                        key={field}
                        label={t(`appearance.fields.${field}`)}
                        description={t(`appearance.help.${field}`)}
                        maxLength={200}
                        {...form.getInputProps(`footer.${field}`)}
                        value={values.footer?.[field] ?? ''}
                      />
                    ),
                  )}
                </SimpleGrid>
                <Textarea
                  label={t('appearance.fields.login_notice')}
                  description={t('appearance.help.login_notice')}
                  autosize
                  minRows={2}
                  maxLength={500}
                  {...form.getInputProps('login_notice')}
                  value={values.login_notice ?? ''}
                />
              </Section>
            </Stack>
          </Grid.Col>
          <Grid.Col span={{ base: 12, lg: 4 }}>
            <Box pos="sticky" top={72}>
              <Preview values={values} scheme={scheme} appearance={appearance} />
            </Box>
          </Grid.Col>
        </Grid>
      </Stack>

      <Modal
        opened={resetting}
        onClose={() => setResetting(false)}
        title={t('appearance.resetTitle')}
      >
        <Stack>
          <Text>{t('appearance.resetText')}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setResetting(false)}>
              {t('common.cancel')}
            </Button>
            <Button
              color="red"
              loading={reset.isPending}
              onClick={() =>
                reset.mutate(undefined, {
                  onSuccess: (next) => {
                    load(next)
                    setResetting(false)
                    notifications.show({ color: 'green', message: t('appearance.resetDone') })
                  },
                  onError,
                })
              }
            >
              {t('appearance.reset')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </form>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card withBorder>
      <Stack>
        <Title order={2} size="h3">
          {title}
        </Title>
        {children}
      </Stack>
    </Card>
  )
}

function ContrastSummary({ problems }: { problems: ContrastCheck[] }) {
  const { t } = useTranslation()
  if (!problems.length) return null
  return (
    <Alert color="red" icon={<IconAlertTriangle size={18} />} title={t('appearance.contrastTitle')}>
      <Stack gap={2}>
        {problems.map((p) => (
          <Text size="sm" key={`${p.scheme}-${p.color}-${p.background}`}>
            {t('appearance.contrastProblem', {
              scheme: t(`appearance.schemes.${p.scheme}`),
              color: t(`appearance.tokens.${p.color}.label`),
              background: t(`appearance.tokens.${p.background}.label`),
              ratio: ratio(p.ratio),
              minimum: ratio(p.minimum),
            })}
          </Text>
        ))}
      </Stack>
    </Alert>
  )
}

function ColorFields({
  form,
  scheme,
  values,
}: {
  form: UseFormReturnType<AppearanceSettings>
  scheme: Scheme
  values: AppearanceSettings
}) {
  const { t } = useTranslation()
  const palette = values.colors![scheme]!
  const checks = contrastChecks(palette, scheme)
  return (
    <SimpleGrid cols={{ base: 1, sm: 2 }}>
      {TOKENS.map((token) => {
        const check = tokenCheck(checks, token)
        const ok = !check || check.ratio >= check.minimum
        return (
          <ColorInput
            key={`${scheme}-${token}`}
            label={t(`appearance.tokens.${token}.label`)}
            description={t(`appearance.tokens.${token}.help`)}
            format="hex"
            withEyeDropper={false}
            error={isHex(palette[token]) ? undefined : t('appearance.invalidColor')}
            rightSection={
              check && (
                <Badge
                  size="sm"
                  variant="light"
                  color={ok ? 'green' : 'red'}
                  leftSection={ok ? <IconCheck size={12} /> : <IconAlertTriangle size={12} />}
                  aria-label={t(ok ? 'appearance.contrastOk' : 'appearance.contrastLow', {
                    ratio: ratio(check.ratio),
                    minimum: ratio(check.minimum),
                  })}
                >
                  {ratio(check.ratio)}
                </Badge>
              )
            }
            rightSectionWidth={84}
            {...form.getInputProps(`colors.${scheme}.${token}`)}
          />
        )
      })}
    </SimpleGrid>
  )
}

function ImageField({ kind, appearance }: { kind: ImageKind; appearance: Appearance }) {
  const { t } = useTranslation()
  const upload = useUploadImage()
  const remove = useDeleteImage()
  const url = imageUrl(appearance, kind)
  const onBrand = kind === 'logo_dark'
  return (
    <Stack gap={4}>
      <Text size="sm" fw={500}>
        {t(`appearance.images.${kind}.label`)}
      </Text>
      <Text size="xs" c="dimmed">
        {t(`appearance.images.${kind}.help`)}
      </Text>
      <Box
        className="cm-image-preview"
        style={{
          background: onBrand ? appearance.colors.light.marca : appearance.colors.light.fondo,
        }}
      >
        {url ? (
          <img src={url} alt={t(`appearance.images.${kind}.label`)} />
        ) : (
          <Text
            size="xs"
            c={
              onBrand
                ? textOnFill(appearance.colors.light.marca)
                : appearance.colors.light['texto-secundario']
            }
          >
            {t('appearance.noImage')}
          </Text>
        )}
      </Box>
      <Group gap="xs">
        <FileButton
          accept={
            kind === 'favicon' ? 'image/svg+xml,image/png' : 'image/svg+xml,image/png,image/webp'
          }
          onChange={(file) =>
            file &&
            upload.mutate(
              { kind, file },
              {
                onSuccess: () =>
                  notifications.show({ color: 'green', message: t('appearance.imageSaved') }),
                onError: (error) =>
                  notifications.show({ color: 'red', message: errorMessage(error, t) }),
              },
            )
          }
        >
          {(props) => (
            <Button
              size="xs"
              variant="light"
              leftSection={<IconUpload size={14} />}
              loading={upload.isPending}
              aria-label={t('appearance.uploadImage', {
                image: t(`appearance.images.${kind}.label`),
              })}
              {...props}
            >
              {t('appearance.upload')}
            </Button>
          )}
        </FileButton>
        {url && (
          <ActionIcon
            variant="subtle"
            color="red"
            loading={remove.isPending}
            aria-label={t('appearance.deleteImage', {
              image: t(`appearance.images.${kind}.label`),
            })}
            onClick={() => remove.mutate(kind)}
          >
            <IconTrash size={16} />
          </ActionIcon>
        )}
      </Group>
    </Stack>
  )
}

/** Vista previa con los valores del formulario (sin guardar): cabecera, menú, texto y controles. */
function Preview({
  values,
  scheme,
  appearance,
}: {
  values: AppearanceSettings
  scheme: Scheme
  appearance: Appearance
}) {
  const { t } = useTranslation()
  const p = values.colors![scheme]!
  const valid = TOKENS.every((token) => isHex(p[token]))
  if (!valid) return null
  const brandHeader = values.header === 'brand'
  const headerBg = brandHeader ? values.colors!.light!.marca : p.fondo
  const headerText = brandHeader ? textOnFill(values.colors!.light!.marca) : p.texto
  const logo = imageUrl(appearance, brandHeader || scheme === 'dark' ? 'logo_dark' : 'logo_light')
  const controls = values.radius?.controls ?? 4
  const cards = values.radius?.cards ?? 8
  return (
    <Card component="section" withBorder p={0} aria-label={t('appearance.preview')}>
      <Text size="sm" fw={500} p="xs">
        {t('appearance.preview')}
      </Text>
      <Box
        style={{
          background: p.fondo,
          color: p.texto,
          fontFamily: values.font_family,
          borderTop: `1px solid ${p['borde-control']}`,
        }}
      >
        <Group
          gap="sm"
          px="sm"
          h={52}
          style={{
            background: headerBg,
            color: headerText,
            borderBottom: brandHeader ? 0 : `1px solid ${p['fondo-alt']}`,
          }}
        >
          {logo && <img src={logo} alt="" height={28} />}
          <Text fw={700} c="inherit" style={{ fontFamily: 'inherit' }}>
            {values.app_name}
          </Text>
        </Group>
        <Group align="stretch" gap={0} wrap="nowrap">
          <Stack gap={2} p={6} w={110} style={{ background: p['fondo-alt'] }}>
            <Text
              size="xs"
              px={6}
              py={4}
              c="inherit"
              style={{ background: p['marca-suave'], boxShadow: `inset 4px 0 0 ${p.marca}` }}
            >
              {t('nav.home')}
            </Text>
            <Text size="xs" px={6} py={4} c="inherit">
              {t('nav.dashboards')}
            </Text>
          </Stack>
          <Stack gap={6} p="sm" style={{ flex: 1 }}>
            <Text fw={700} size="lg" c="inherit" style={{ fontFamily: 'inherit' }}>
              {t('appearance.previewTitle')}
            </Text>
            <Text size="xs" style={{ color: p['texto-secundario'] }}>
              {t('appearance.previewSecondary')}
            </Text>
            <Text size="xs" style={{ color: p.enlace, textDecoration: 'underline' }}>
              {t('appearance.previewLink')}
            </Text>
            <Box
              style={{
                border: `1px solid ${p['borde-control']}`,
                borderRadius: controls,
                padding: '4px 8px',
                fontSize: 12,
              }}
            >
              {t('appearance.previewInput')}
            </Box>
            <Text size="xs" style={{ color: p.error }}>
              {t('appearance.previewError')}
            </Text>
            <Group gap={6}>
              <Box
                px={10}
                py={6}
                style={{
                  background: p.marca,
                  color: textOnFill(p.marca),
                  borderRadius: controls,
                  fontSize: 12,
                  fontWeight: 600,
                }}
              >
                {t('common.save')}
              </Box>
              <Box
                px={10}
                py={6}
                style={{
                  border: `1px solid ${p.marca}`,
                  color: p.texto,
                  borderRadius: controls,
                  fontSize: 12,
                }}
              >
                {t('common.cancel')}
              </Box>
            </Group>
            <Box
              p={6}
              style={{
                borderRadius: cards,
                border: `1px solid ${p.exito}`,
                color: p.exito,
                fontSize: 12,
              }}
            >
              {t('appearance.previewSuccess')}
            </Box>
          </Stack>
        </Group>
      </Box>
    </Card>
  )
}
