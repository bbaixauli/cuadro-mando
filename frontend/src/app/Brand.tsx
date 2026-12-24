import { Anchor, Divider, Group, Text, useComputedColorScheme } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { logoFor, useAppearance } from '../api/appearance'
import { useInfo } from '../api/queries'

/** Identificador: logo, separador y nombre de la aplicación (manual de estilos 2.6). */
export function BrandMark({ onBrand = false, size = 'lg' }: { onBrand?: boolean; size?: string }) {
  const appearance = useAppearance()
  const scheme = useComputedColorScheme('light')
  const logo = logoFor(appearance, onBrand || scheme === 'dark')
  return (
    <Group gap="sm" wrap="nowrap">
      {logo && (
        <>
          <img
            src={logo}
            alt={appearance.organization ?? appearance.app_name}
            height={40}
            className="cm-logo"
          />
          <Divider orientation="vertical" color="currentColor" />
        </>
      )}
      {/* El nombre no es un encabezado: el único <h1> es el título de cada página. */}
      <Text fw={700} size={size} component="span" c="inherit">
        {appearance.app_name}
      </Text>
    </Group>
  )
}

/** Pie: versión, unidad responsable, declaración de accesibilidad y soporte (manual 4.1). */
export function AppFooter() {
  const { t } = useTranslation()
  const appearance = useAppearance()
  const info = useInfo()
  const { unit, accessibility_url, support_text, support_url } = appearance.footer
  return (
    <Group component="footer" className="cm-footer" gap="md" mt="xl" pt="sm">
      <Text size="sm" c="dimmed">
        {info.data
          ? t('footer.version', { app: appearance.app_name, version: info.data.version })
          : appearance.app_name}
      </Text>
      {unit && (
        <Text size="sm" c="dimmed">
          {unit}
        </Text>
      )}
      {accessibility_url && (
        <Anchor size="sm" href={accessibility_url}>
          {t('footer.accessibility')}
        </Anchor>
      )}
      {support_url ? (
        <Anchor size="sm" href={support_url}>
          {support_text || t('footer.support')}
        </Anchor>
      ) : (
        support_text && (
          <Text size="sm" c="dimmed">
            {support_text}
          </Text>
        )
      )}
    </Group>
  )
}
