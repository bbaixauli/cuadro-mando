import { ActionIcon, Switch, Table, Text, Tooltip, VisuallyHidden } from '@mantine/core'
import { IconStar, IconStarFilled } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import { type FavoriteType, useFavoriteIds, useToggleFavorite } from '../api/favorites'
import { useViewAs } from '../api/viewAs'

/** Estrella para marcar o quitar un favorito. En «ver como» no se muestra (solo lectura). */
export function FavoriteButton({
  type,
  id,
  name,
  size = 'md',
}: {
  type: FavoriteType
  id: number
  name: string
  size?: 'sm' | 'md' | 'lg'
}) {
  const { t } = useTranslation()
  const ids = useFavoriteIds(type)
  const toggle = useToggleFavorite()
  const viewAs = useViewAs()
  if (viewAs) return null
  const on = ids.has(id)
  const label = t(on ? 'favorites.remove' : 'favorites.add', { name })
  return (
    <Tooltip label={label} withArrow openDelay={400}>
      <ActionIcon
        variant="subtle"
        color={on ? 'yellow' : 'gray'}
        size={size}
        aria-label={label}
        aria-pressed={on}
        loading={toggle.isPending}
        onClick={() => toggle.mutate({ type, id, on: !on })}
      >
        {on ? <IconStarFilled size={18} /> : <IconStar size={18} />}
      </ActionIcon>
    </Tooltip>
  )
}

/** Interruptor del filtro y, si no queda nada, el aviso. */
export function FavoritesSwitch({
  only,
  setOnly,
  empty,
}: {
  only: boolean
  setOnly: (only: boolean) => void
  empty: boolean
}) {
  const { t } = useTranslation()
  return (
    <>
      <Switch
        label={t('favorites.only')}
        checked={only}
        onChange={(e) => setOnly(e.currentTarget.checked)}
      />
      {only && empty && (
        <Text c="dimmed" ta="center">
          {t('favorites.none')}
        </Text>
      )}
    </>
  )
}

/** Encabezado de la columna de la estrella (solo para lectores de pantalla). */
export function FavoriteTh() {
  const { t } = useTranslation()
  return (
    <Table.Th w={44}>
      <VisuallyHidden>{t('favorites.column')}</VisuallyHidden>
    </Table.Th>
  )
}
