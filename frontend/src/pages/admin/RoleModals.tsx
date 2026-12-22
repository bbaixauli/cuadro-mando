import {
  ActionIcon,
  Badge,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  Modal,
  Stack,
  Table,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Title,
} from '@mantine/core'
import { useForm } from '@mantine/form'
import { notifications } from '@mantine/notifications'
import { IconX } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { type Permission, useCan } from '../../api/auth'
import {
  type Role,
  type RoleDetail,
  useCreateRole,
  useDeleteRole,
  useRole,
  useRoleCatalog,
  useSetGrant,
  useUpdateRole,
} from '../../api/roles'
import { useInfo } from '../../api/queries'
import { FormActions, FormError } from '../../components/FormParts'

interface RoleValues {
  name: string
  description: string
  permissions: Permission[]
  ldap_groups: string[]
}

function useRoleForm(initialValues: RoleValues) {
  const { t } = useTranslation()
  return useForm<RoleValues>({
    initialValues,
    validate: { name: (v) => (v.trim() ? null : t('auth.required')) },
  })
}

/** Campos comunes de alta y edición. Solo se pueden marcar los permisos que uno tiene. */
function RoleFields({ form }: { form: ReturnType<typeof useRoleForm> }) {
  const { t } = useTranslation()
  const catalog = useRoleCatalog()
  const can = useCan()
  const ldapEnabled = useInfo().data?.ldap_enabled ?? false
  return (
    <>
      <TextInput label={t('roles.name')} {...form.getInputProps('name')} />
      <Textarea label={t('roles.description')} autosize {...form.getInputProps('description')} />
      {(ldapEnabled || form.values.ldap_groups.length > 0) && (
        <TagsInput
          label={t('roles.ldapGroups')}
          description={t('roles.ldapGroupsHelp')}
          splitChars={[',', ';']}
          clearable
          {...form.getInputProps('ldap_groups')}
        />
      )}
      <Checkbox.Group label={t('roles.permissions')} {...form.getInputProps('permissions')}>
        <Stack gap="xs" mt="xs">
          {catalog.data?.permissions.map((p) => (
            <Checkbox
              key={p}
              value={p}
              label={t(`permissions.${p}.label`)}
              description={t(`permissions.${p}.help`)}
              disabled={!can(p)}
            />
          ))}
        </Stack>
      </Checkbox.Group>
    </>
  )
}

function toBody(values: RoleValues) {
  return {
    name: values.name.trim(),
    description: values.description.trim() || null,
    permissions: values.permissions,
    ldap_groups: values.ldap_groups,
  }
}

export function CreateRoleModal({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const create = useCreateRole()
  const form = useRoleForm({ name: '', description: '', permissions: [], ldap_groups: [] })
  const close = () => {
    form.reset()
    create.reset()
    onClose()
  }

  return (
    <Modal opened={opened} onClose={close} title={t('roles.create')} size="lg">
      <form
        onSubmit={form.onSubmit((values) =>
          create.mutate(toBody(values), {
            onSuccess: () => {
              notifications.show({ color: 'green', message: t('roles.created') })
              close()
            },
          }),
        )}
      >
        <Stack>
          <FormError error={create.error} />
          <RoleFields form={form} />
          <FormActions onCancel={close} loading={create.isPending} />
        </Stack>
      </form>
    </Modal>
  )
}

export function EditRoleModal({ role, onClose }: { role: Role | null; onClose: () => void }) {
  const { t } = useTranslation()
  const detail = useRole(role?.id ?? null)
  return (
    <Modal opened={role !== null} onClose={onClose} title={t('roles.edit')} size="lg">
      {role && !detail.data && <Loader aria-label="Cargando" />}
      {/* key: formulario nuevo para cada rol */}
      {role && detail.data && <EditRoleForm key={role.id} role={detail.data} onClose={onClose} />}
    </Modal>
  )
}

function EditRoleForm({ role, onClose }: { role: RoleDetail; onClose: () => void }) {
  const { t } = useTranslation()
  const update = useUpdateRole()
  const form = useRoleForm({
    name: role.name,
    description: role.description ?? '',
    permissions: role.permissions,
    ldap_groups: role.ldap_groups,
  })

  return (
    <Stack>
      <form
        onSubmit={form.onSubmit((values) =>
          update.mutate(
            { id: role.id, ...toBody(values) },
            {
              onSuccess: () => {
                notifications.show({ color: 'green', message: t('roles.updated') })
                onClose()
              },
            },
          ),
        )}
      >
        <Stack>
          <FormError error={update.error} />
          <RoleFields form={form} />
          <FormActions onCancel={onClose} loading={update.isPending} />
        </Stack>
      </form>
      <Divider />
      <RoleGrants role={role} />
    </Stack>
  )
}

/** Permisos del rol sobre objetos concretos: se consultan y se quitan aquí; se conceden en cada objeto. */
function RoleGrants({ role }: { role: RoleDetail }) {
  const { t } = useTranslation()
  const setGrant = useSetGrant()
  return (
    <Stack gap="xs">
      <Title order={3} size="h5">
        {t('roles.grants')}
      </Title>
      <Text size="sm" c="dimmed">
        {t('roles.grantsHelp')}
      </Text>
      {role.grants.length === 0 ? (
        <Text size="sm">{t('roles.noGrants')}</Text>
      ) : (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('roles.objectType')}</Table.Th>
              <Table.Th>{t('roles.objectId')}</Table.Th>
              <Table.Th>{t('roles.permissions')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {role.grants.map((grant) => {
              const object = `${t(`objectTypes.${grant.object_type}`)} ${grant.object_id}`
              return (
                <Table.Tr key={`${grant.object_type}:${grant.object_id}`}>
                  <Table.Td>{t(`objectTypes.${grant.object_type}`)}</Table.Td>
                  <Table.Td>{grant.object_id}</Table.Td>
                  <Table.Td>
                    <Group gap={4}>
                      {grant.permissions.map((p) => (
                        <Badge key={p} variant="light">
                          {t(`objectPermissions.${p}`)}
                        </Badge>
                      ))}
                    </Group>
                  </Table.Td>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t('roles.removeGrant', { object })}
                      loading={setGrant.isPending}
                      onClick={() =>
                        setGrant.mutate(
                          {
                            roleId: role.id,
                            objectType: grant.object_type,
                            objectId: grant.object_id,
                            permissions: [],
                          },
                          {
                            onSuccess: () =>
                              notifications.show({
                                color: 'green',
                                message: t('roles.grantRemoved'),
                              }),
                          },
                        )
                      }
                    >
                      <IconX size={16} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              )
            })}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  )
}

export function DeleteRoleModal({ role, onClose }: { role: Role | null; onClose: () => void }) {
  const { t } = useTranslation()
  const remove = useDeleteRole()
  return (
    <Modal opened={role !== null} onClose={onClose} title={t('roles.delete')}>
      {role && (
        <Stack>
          <Text>{t('roles.confirmDelete', { name: role.name, count: role.user_count })}</Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              {t('common.cancel')}
            </Button>
            <Button
              color="red"
              loading={remove.isPending}
              onClick={() =>
                remove.mutate(role.id, {
                  onSuccess: () => {
                    notifications.show({ color: 'green', message: t('roles.deleted') })
                    onClose()
                  },
                })
              }
            >
              {t('common.delete')}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  )
}
