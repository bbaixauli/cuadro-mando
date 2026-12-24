import {
  ActionIcon,
  Alert,
  Button,
  Card,
  Group,
  Loader,
  MultiSelect,
  Select,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconArrowDown, IconArrowUp, IconPlus, IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useDashboards } from '../../api/dashboards'
import { useDatasets } from '../../api/datasets'
import type { FavoriteType } from '../../api/favorites'
import { type HomeSettings, useHomeSettings, useSaveHomeSettings } from '../../api/homeSettings'
import { useSavedQueries } from '../../api/savedQueries'
import { useTables } from '../../api/tables'
import { errorMessage } from '../../app/errorMessage'

const MAX_LINKS = 6
const MAX_FEATURED = 20

interface Link {
  label: string
  url: string
}

interface Item {
  object_type: FavoriteType
  object_id: number
  name: string
  role_ids: number[]
  roles_without_access: number[]
  unpublished: boolean
}

/** Administración → Apariencia → Página de inicio: bienvenida y destacados (#121). */
export function HomeSettingsPanel() {
  const { t } = useTranslation()
  const settings = useHomeSettings()
  if (settings.isError) return <Alert color="red">{errorMessage(settings.error, t)}</Alert>
  if (!settings.data) return <Loader aria-label={t('common.loading')} />
  return <HomeSettingsForm settings={settings.data} />
}

const key = (item: Pick<Item, 'object_type' | 'object_id'>) =>
  `${item.object_type}:${item.object_id}`

function HomeSettingsForm({ settings }: { settings: HomeSettings }) {
  const { t } = useTranslation()
  const save = useSaveHomeSettings()
  const [text, setText] = useState(settings.welcome.text ?? '')
  const [links, setLinks] = useState<Link[]>(settings.welcome.links ?? [])
  const [items, setItems] = useState<Item[]>(settings.featured)
  const roleNames = new Map(settings.roles.map((r) => [r.id, r.name]))

  const load = (saved: HomeSettings) => {
    setText(saved.welcome.text ?? '')
    setLinks(saved.welcome.links ?? [])
    setItems(saved.featured)
  }

  const move = (index: number, delta: number) => {
    const next = [...items]
    const [item] = next.splice(index, 1)
    next.splice(index + delta, 0, item!)
    setItems(next)
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    save.mutate(
      {
        welcome: { text: text.trim() || null, links },
        featured: items.map(({ object_type, object_id, role_ids }) => ({
          object_type,
          object_id,
          role_ids,
        })),
      },
      {
        onSuccess: (saved) => {
          load(saved)
          notifications.show({ color: 'green', message: t('homeSettings.saved') })
        },
      },
    )
  }

  return (
    <form onSubmit={submit}>
      <Stack>
        <Text c="dimmed" size="sm">
          {t('homeSettings.intro')}
        </Text>
        <Card withBorder>
          <Stack>
            <Title order={2} size="h3">
              {t('homeSettings.welcome')}
            </Title>
            <Textarea
              label={t('homeSettings.text')}
              description={t('homeSettings.textHelp')}
              autosize
              minRows={3}
              maxLength={2000}
              value={text}
              onChange={(e) => setText(e.currentTarget.value)}
            />
            {links.map((link, index) => (
              <Group key={index} align="flex-end" wrap="nowrap">
                <TextInput
                  label={t('homeSettings.linkLabel', { n: index + 1 })}
                  required
                  maxLength={80}
                  value={link.label}
                  onChange={(e) => {
                    const label = e.currentTarget.value
                    setLinks(links.map((l, i) => (i === index ? { ...l, label } : l)))
                  }}
                />
                <TextInput
                  style={{ flex: 1 }}
                  label={t('homeSettings.linkUrl', { n: index + 1 })}
                  required
                  placeholder="https://"
                  value={link.url}
                  onChange={(e) => {
                    const url = e.currentTarget.value
                    setLinks(links.map((l, i) => (i === index ? { ...l, url } : l)))
                  }}
                />
                <ActionIcon
                  variant="subtle"
                  color="red"
                  size="lg"
                  aria-label={t('homeSettings.removeLink', { n: index + 1 })}
                  onClick={() => setLinks(links.filter((_, i) => i !== index))}
                >
                  <IconTrash size={18} />
                </ActionIcon>
              </Group>
            ))}
            <Group>
              <Button
                variant="default"
                leftSection={<IconPlus size={16} />}
                disabled={links.length >= MAX_LINKS}
                onClick={() => setLinks([...links, { label: '', url: '' }])}
              >
                {t('homeSettings.addLink')}
              </Button>
            </Group>
          </Stack>
        </Card>

        <Card withBorder>
          <Stack>
            <Title order={2} size="h3">
              {t('homeSettings.featured')}
            </Title>
            <Text c="dimmed" size="sm">
              {t('homeSettings.featuredHelp')}
            </Text>
            {items.length > 0 && (
              <Table>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>{t('homeSettings.object')}</Table.Th>
                    <Table.Th>{t('homeSettings.roles')}</Table.Th>
                    <Table.Th>{t('homeSettings.actions')}</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {items.map((item, index) => {
                    const blocked = item.roles_without_access.filter((r) =>
                      item.role_ids.includes(r),
                    )
                    return (
                      <Table.Tr key={key(item)}>
                        <Table.Td>
                          <Text fw={500}>{item.name}</Text>
                          <Text size="xs" c="dimmed">
                            {t(`home.types.${item.object_type}`)}
                          </Text>
                          {item.unpublished && (
                            <Text size="xs" c="orange.9">
                              {t('homeSettings.unpublished')}
                            </Text>
                          )}
                          {blocked.length > 0 && (
                            <Text size="xs" c="orange.9">
                              {t('homeSettings.noAccess', {
                                roles: blocked.map((r) => roleNames.get(r) ?? r).join(', '),
                              })}
                            </Text>
                          )}
                        </Table.Td>
                        <Table.Td>
                          <MultiSelect
                            aria-label={t('homeSettings.rolesFor', { name: item.name })}
                            placeholder={item.role_ids.length ? undefined : t('homeSettings.all')}
                            data={settings.roles.map((r) => ({
                              value: String(r.id),
                              label: r.name,
                            }))}
                            value={item.role_ids.map(String)}
                            onChange={(value) =>
                              setItems(
                                items.map((it, i) =>
                                  i === index ? { ...it, role_ids: value.map(Number) } : it,
                                ),
                              )
                            }
                            searchable
                            clearable
                          />
                        </Table.Td>
                        <Table.Td>
                          <Group gap={4} wrap="nowrap">
                            <ActionIcon
                              variant="subtle"
                              aria-label={t('homeSettings.up', { name: item.name })}
                              disabled={index === 0}
                              onClick={() => move(index, -1)}
                            >
                              <IconArrowUp size={16} />
                            </ActionIcon>
                            <ActionIcon
                              variant="subtle"
                              aria-label={t('homeSettings.down', { name: item.name })}
                              disabled={index === items.length - 1}
                              onClick={() => move(index, 1)}
                            >
                              <IconArrowDown size={16} />
                            </ActionIcon>
                            <ActionIcon
                              variant="subtle"
                              color="red"
                              aria-label={t('homeSettings.remove', { name: item.name })}
                              onClick={() => setItems(items.filter((_, i) => i !== index))}
                            >
                              <IconTrash size={16} />
                            </ActionIcon>
                          </Group>
                        </Table.Td>
                      </Table.Tr>
                    )
                  })}
                </Table.Tbody>
              </Table>
            )}
            {items.length < MAX_FEATURED && (
              <AddFeatured
                exclude={new Set(items.map(key))}
                onAdd={(item) => setItems([...items, item])}
              />
            )}
          </Stack>
        </Card>

        {save.error && <Alert color="red">{errorMessage(save.error, t)}</Alert>}
        <Group justify="flex-end">
          <Button type="submit" loading={save.isPending}>
            {t('homeSettings.save')}
          </Button>
        </Group>
      </Stack>
    </form>
  )
}

/** Buscador de los objetos que puede ver quien configura, para destacarlos. */
function AddFeatured({ exclude, onAdd }: { exclude: Set<string>; onAdd: (item: Item) => void }) {
  const { t } = useTranslation()
  const dashboards = useDashboards()
  const queries = useSavedQueries()
  const tables = useTables()
  const datasets = useDatasets()
  const groups: [FavoriteType, { id: number; name: string }[] | undefined][] = [
    ['dashboard', dashboards.data],
    ['query', queries.data],
    ['table', tables.data],
    ['dataset', datasets.data?.filter((d) => d.kind === 'combined')],
  ]
  const names = new Map<string, string>()
  const data = groups.map(([type, list]) => ({
    group: t(`homeSettings.groups.${type}`),
    items: (list ?? [])
      .filter((o) => !exclude.has(`${type}:${o.id}`))
      .map((o) => {
        names.set(`${type}:${o.id}`, o.name)
        return { value: `${type}:${o.id}`, label: o.name }
      }),
  }))
  return (
    <Select
      label={t('homeSettings.add')}
      placeholder={t('homeSettings.addPlaceholder')}
      data={data}
      searchable
      value={null}
      nothingFoundMessage={t('homeSettings.nothing')}
      onChange={(value) => {
        if (!value) return
        const [type, id] = value.split(':')
        onAdd({
          object_type: type as FavoriteType,
          object_id: Number(id),
          name: names.get(value) ?? value,
          role_ids: [],
          roles_without_access: [],
          unpublished: false,
        })
      }}
    />
  )
}
