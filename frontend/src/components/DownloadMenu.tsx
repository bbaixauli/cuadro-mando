import { Button, Menu } from '@mantine/core'
import { notifications } from '@mantine/notifications'
import { IconDownload, IconFileSpreadsheet, IconFileText, IconJson } from '@tabler/icons-react'
import { useTranslation } from 'react-i18next'
import {
  type DatasetQueryInput,
  type ExportFormat,
  type ExportRequest,
  useDownloadDataset,
} from '../api/exports'
import { errorMessage } from '../app/errorMessage'

interface Props {
  datasetId: number
  /** Filtros, agrupación y orden actuales: se exporta lo mismo que se ve (sin paginar). */
  query?: DatasetQueryInput
  /** Snapshot anterior que se descarga (sin él, el último). */
  snapshotId?: number | null
  disabled?: boolean
}

/** Menú «Descargar» de un dataset en CSV, Excel o JSON. */
export function DownloadMenu({ datasetId, query = {}, snapshotId = null, disabled }: Props) {
  const { t } = useTranslation()
  const download = useDownloadDataset()

  const run = (format: ExportFormat, csvDelimiter: ',' | ';' = ',') =>
    download.mutate(
      {
        datasetId,
        body: { ...query, format, csv_delimiter: csvDelimiter } as ExportRequest,
        snapshotId,
      },
      {
        onSuccess: (result) =>
          result.kind === 'queued' &&
          notifications.show({
            color: 'blue',
            title: t('downloads.queuedTitle'),
            message: t('downloads.queued'),
          }),
        onError: (error) => notifications.show({ color: 'red', message: errorMessage(error, t) }),
      },
    )

  return (
    <Menu position="bottom-end" withinPortal>
      <Menu.Target>
        <Button
          variant="light"
          leftSection={<IconDownload size={16} />}
          loading={download.isPending}
          disabled={disabled}
        >
          {t('downloads.download')}
        </Button>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Item leftSection={<IconFileSpreadsheet size={16} />} onClick={() => run('xlsx')}>
          {t('downloads.xlsx')}
        </Menu.Item>
        <Menu.Item leftSection={<IconFileText size={16} />} onClick={() => run('csv')}>
          {t('downloads.csv')}
        </Menu.Item>
        <Menu.Item leftSection={<IconFileText size={16} />} onClick={() => run('csv', ';')}>
          {t('downloads.csvSemicolon')}
        </Menu.Item>
        <Menu.Item leftSection={<IconJson size={16} />} onClick={() => run('json')}>
          {t('downloads.json')}
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  )
}
