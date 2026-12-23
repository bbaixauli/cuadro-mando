import {
  ActionIcon,
  Alert,
  Checkbox,
  Group,
  Loader,
  Modal,
  Select,
  Stack,
  Table,
  Text,
} from '@mantine/core'
import { IconTrash } from '@tabler/icons-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { components } from '../api/schema'
import { type ObjectType, useShare, useSharing } from '../api/sharing'
import { errorMessage } from '../app/errorMessage'

type ObjectPermission = components['schemas']['ObjectPermission']
const PERMISSIONS: ObjectPermission[] = ['view', 'edit', 'execute', 'download']

interface Props {
  objectType: ObjectType
  objectId: number
  name: string
  opened: boolean
  onClose: () => void
}

/** Diálogo «Compartir»: permisos de cada rol sobre un objeto (consulta, cuadro de mando…). */
export function ShareModal({ objectType, objectId, name, opened, onClose }: Props) {
  const { t } = useTranslation()
  return (
    <Modal opened={opened} onClose={onClose} title={t('sharing.title', { name })} size="lg">
      {opened && <ShareContent objectType={objectType} objectId={objectId} />}
    </Modal>
  )
}

function ShareContent({ objectType, objectId }: { objectType: ObjectType; objectId: number }) {
  const { t } = useTranslation()
  const sharing = useSharing(objectType, objectId)
  const share = useShare(objectType, objectId)
  // Roles añadidos en el diálogo que aún no tienen permisos guardados.
  const [added, setAdded] = useState<number[]>([])

  if (sharing.isPending) return <Loader size="sm" aria-label={t('explorer.loading')} />
  if (sharing.error) return <Alert color="red">{errorMessage(sharing.error, t)}</Alert>

  const data = sharing.data
  const granted = new Map(data.grants.map((g) => [g.role_id, g.permissions]))
  const rows = [
    ...data.grants.map((g) => ({ id: g.role_id, name: g.role_name })),
    ...added
      .filter((id) => !granted.has(id))
      .map((id) => ({ id, name: data.roles.find((r) => r.id === id)?.name ?? String(id) })),
  ]
  const shown = new Set(rows.map((r) => r.id))
  const candidates = data.roles.filter((r) => !shown.has(r.id))

  const set = (roleId: number, permissions: ObjectPermission[]) =>
    share.mutate(
      { roleId, permissions },
      {
        onSuccess: () =>
          permissions.length === 0 && setAdded((a) => a.filter((id) => id !== roleId)),
      },
    )

  return (
    <Stack>
      <Text size="sm" c="dimmed">
        {t('sharing.intro')}
      </Text>
      {rows.length === 0 ? (
        <Text size="sm">{t('sharing.noGrants')}</Text>
      ) : (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('sharing.role')}</Table.Th>
              {PERMISSIONS.map((p) => (
                <Table.Th key={p}>{t(`sharing.permissions.${p}`)}</Table.Th>
              ))}
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((role) => {
              const current = granted.get(role.id) ?? []
              return (
                <Table.Tr key={role.id}>
                  <Table.Td>{role.name}</Table.Td>
                  {PERMISSIONS.map((p) => (
                    <Table.Td key={p}>
                      <Checkbox
                        aria-label={t('sharing.permissionFor', {
                          permission: t(`sharing.permissions.${p}`),
                          role: role.name,
                        })}
                        checked={current.includes(p)}
                        disabled={share.isPending || !data.my_permissions.includes(p)}
                        onChange={(e) =>
                          set(
                            role.id,
                            e.currentTarget.checked
                              ? [...current, p]
                              : current.filter((x) => x !== p),
                          )
                        }
                      />
                    </Table.Td>
                  ))}
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t('sharing.remove', { name: role.name })}
                      onClick={() =>
                        current.length
                          ? set(role.id, [])
                          : setAdded((a) => a.filter((id) => id !== role.id))
                      }
                    >
                      <IconTrash size={16} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      )}
      {share.error && <Alert color="red">{errorMessage(share.error, t)}</Alert>}
      <Group>
        <Select
          label={t('sharing.addRole')}
          placeholder={t('sharing.role')}
          data={candidates.map((r) => ({ value: String(r.id), label: r.name }))}
          value={null}
          onChange={(value) => value && setAdded((a) => [...a, Number(value)])}
          searchable
          disabled={candidates.length === 0}
        />
      </Group>
    </Stack>
  )
}
