import React, { useState } from 'react';
import {
  Stack,
  Paper,
  Group,
  Text,
  ActionIcon,
  ThemeIcon,
  Badge,
  Select,
  TextInput,
  Divider,
  Alert,
} from '@mantine/core';
import {
  IconDownload,
  IconTrash,
  IconRestore,
  IconFile,
  IconFileText,
  IconPhoto,
  IconSearch,
  IconSortAscending,
  IconSortDescending,
  IconFolder,
  IconCloud,
  IconAlertTriangle,
  IconClock,
  IconEye,
  IconCopy,
  IconX,
  IconUnlink,
  IconBodyScan,
} from '@tabler/icons-react';
import { notifications } from '@mantine/notifications';
import { useTranslation } from 'react-i18next';
import { isImagingAttachment } from '../../constants/imagingConstants';
import { useDateFormat } from '../../hooks/useDateFormat';

const FileList = ({
  files = [],
  filesToDelete = [],
  syncStatus = {}, // Object mapping file.id to sync status
  showActions = true,
  showDescriptions = true,
  onDownload,
  onDelete,
  onPreview,
  onRestore,
  onView,
  onConvertToImaging,
  className = '',
}) => {
  const { formatDate } = useDateFormat();
  const { t } = useTranslation('documents');
  const [sortBy, setSortBy] = useState('uploaded_at');
  const [sortOrder, setSortOrder] = useState('desc');
  const [searchTerm, setSearchTerm] = useState('');
  const [filterByType, setFilterByType] = useState('');

  const getViewUnavailableMessage = (reason, file) => {
    switch (reason) {
      case 'stored_elsewhere':
        return t('fileList.viewUnavailable.storedElsewhere', {
          service: getStorageBackendInfo(file.storage_backend).label,
        });
      case 'processing':
        return t('fileList.viewUnavailable.processing');
      case 'missing':
        return t('fileList.viewUnavailable.missing');
      default:
        return t('fileList.viewUnavailable.unavailable');
    }
  };

  const showViewUnavailable = (file, unavailableReason) => {
    notifications.show({
      title: t('fileList.viewUnavailable.title'),
      message: getViewUnavailableMessage(unavailableReason, file),
      color: 'yellow',
    });
  };

  // The view URL opens in a new tab, so a backend error there would render as
  // raw JSON. Tell the user why the document can't be opened instead.
  const handleViewClick = (file, unavailableReason) => {
    if (unavailableReason) {
      showViewUnavailable(file, unavailableReason);
      return;
    }
    onView(file.id, file.file_name);
  };

  const handleDownloadClick = file => {
    if (file.stored_elsewhere) {
      showViewUnavailable(file, 'stored_elsewhere');
      return;
    }
    onDownload(file.id, file.file_name);
  };

  // Get file icon and color based on type
  const getFileIcon = (fileName, fileType) => {
    const extension = fileName.split('.').pop()?.toLowerCase();
    const mimeType = fileType?.toLowerCase();

    if (
      mimeType?.startsWith('image/') ||
      ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'tiff'].includes(extension)
    ) {
      return { icon: IconPhoto, color: 'blue' };
    }

    if (extension === 'pdf' || mimeType === 'application/pdf') {
      return { icon: IconFile, color: 'red' };
    }

    if (['doc', 'docx'].includes(extension) || mimeType?.includes('word')) {
      return { icon: IconFileText, color: 'blue' };
    }

    if (['xls', 'xlsx'].includes(extension) || mimeType?.includes('excel')) {
      return { icon: IconFileText, color: 'green' };
    }

    return { icon: IconFile, color: 'gray' };
  };

  // Get storage backend icon and info
  const getStorageBackendInfo = storageBackend => {
    if (storageBackend === 'paperless') {
      return {
        icon: IconCloud,
        color: 'green',
        label: 'Paperless',
        description: 'Stored in paperless-ngx',
      };
    }
    if (storageBackend === 'papra') {
      return {
        icon: IconCloud,
        color: 'teal',
        label: 'Papra',
        description: 'Stored in Papra',
      };
    }
    return {
      icon: IconFolder,
      color: 'blue',
      label: 'Local',
      description: 'Stored locally',
    };
  };

  // Check if file type is viewable in browser
  const isFileViewable = (fileName, fileType) => {
    const extension = fileName?.split('.').pop()?.toLowerCase();
    const mimeType = fileType?.toLowerCase();

    // PDF files
    if (extension === 'pdf' || mimeType === 'application/pdf') {
      return true;
    }

    // Image files
    if (
      mimeType?.startsWith('image/') ||
      ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'svg', 'webp'].includes(extension)
    ) {
      return true;
    }

    // Text files
    if (
      mimeType?.startsWith('text/') ||
      ['txt', 'md', 'csv', 'log'].includes(extension)
    ) {
      return true;
    }

    // Web files (HTML, XML, etc.)
    if (
      ['html', 'htm', 'xml', 'json'].includes(extension) ||
      ['text/html', 'application/xml', 'text/xml', 'application/json'].includes(
        mimeType
      )
    ) {
      return true;
    }

    return false;
  };

  // Format file size
  const formatFileSize = bytes => {
    if (!bytes) return 'Unknown size';
    if (bytes === 0) return '0 Bytes';

    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
  };

  // Filter and sort files
  const processedFiles = React.useMemo(() => {
    let filtered = [...files];

    // Apply search filter
    if (searchTerm) {
      const lowerSearchTerm = searchTerm.toLowerCase();
      filtered = filtered.filter(
        file =>
          file.file_name?.toLowerCase().includes(lowerSearchTerm) ||
          file.description?.toLowerCase().includes(lowerSearchTerm)
      );
    }

    // Apply type filter
    if (filterByType) {
      filtered = filtered.filter(file => {
        const extension = file.file_name?.split('.').pop()?.toLowerCase();
        return extension === filterByType.toLowerCase();
      });
    }

    // Apply sorting
    filtered.sort((a, b) => {
      let aValue, bValue;

      switch (sortBy) {
        case 'file_name':
          aValue = a.file_name?.toLowerCase() || '';
          bValue = b.file_name?.toLowerCase() || '';
          break;
        case 'file_size':
          aValue = a.file_size || 0;
          bValue = b.file_size || 0;
          break;
        case 'uploaded_at':
          aValue = new Date(a.uploaded_at || 0);
          bValue = new Date(b.uploaded_at || 0);
          break;
        case 'file_type':
          aValue = a.file_type?.toLowerCase() || '';
          bValue = b.file_type?.toLowerCase() || '';
          break;
        default:
          aValue = '';
          bValue = '';
      }

      if (sortOrder === 'asc') {
        return aValue > bValue ? 1 : -1;
      } else {
        return aValue < bValue ? 1 : -1;
      }
    });

    return filtered;
  }, [files, searchTerm, filterByType, sortBy, sortOrder]);

  // Get unique file types for filter dropdown
  const fileTypes = React.useMemo(() => {
    const types = files
      .map(file => file.file_name?.split('.').pop()?.toLowerCase())
      .filter(Boolean);
    return [...new Set(types)].sort();
  }, [files]);

  // Toggle sort order
  const toggleSortOrder = () => {
    setSortOrder(prev => (prev === 'asc' ? 'desc' : 'asc'));
  };

  if (files.length === 0) {
    return (
      <Paper withBorder p="md" ta="center" className={className}>
        <Stack align="center" gap="sm">
          <ThemeIcon size="xl" variant="light" color="gray">
            <IconFile size={24} />
          </ThemeIcon>
          <Text c="dimmed">{t('fileList.noFiles')}</Text>
        </Stack>
      </Paper>
    );
  }

  return (
    <Stack gap="md" className={className}>
      {/* Filters and Search */}
      <Paper withBorder p="sm">
        <Group gap="md" align="flex-end">
          <TextInput
            placeholder="Search files..."
            leftSection={<IconSearch size={16} />}
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
            style={{ flex: 1 }}
          />

          <Select
            placeholder="Filter by type"
            data={[
              { value: '', label: 'All types' },
              ...fileTypes.map(type => ({
                value: type,
                label: type.toUpperCase(),
              })),
            ]}
            value={filterByType}
            onChange={value => setFilterByType(value || '')}
            clearable
            style={{ minWidth: 120 }}
            comboboxProps={{ withinPortal: true, zIndex: 2100 }}
          />

          <Select
            placeholder="Sort by"
            data={[
              { value: 'uploaded_at', label: 'Upload Date' },
              { value: 'file_name', label: 'Name' },
              { value: 'file_size', label: 'Size' },
              { value: 'file_type', label: 'Type' },
            ]}
            value={sortBy}
            onChange={value => setSortBy(value || 'uploaded_at')}
            style={{ minWidth: 120 }}
            comboboxProps={{ withinPortal: true, zIndex: 2100 }}
          />

          <ActionIcon
            variant="light"
            onClick={toggleSortOrder}
            title={`Sort ${sortOrder === 'asc' ? 'ascending' : 'descending'}`}
          >
            {sortOrder === 'asc' ? (
              <IconSortAscending size={16} />
            ) : (
              <IconSortDescending size={16} />
            )}
          </ActionIcon>
        </Group>
      </Paper>

      {/* Files List */}
      <Stack gap="sm">
        {processedFiles.length === 0 ? (
          <Alert color="gray" variant="light">
            {t('fileList.noMatch')}
          </Alert>
        ) : (
          processedFiles.map(file => {
            const { icon: FileIcon, color } = getFileIcon(
              file.file_name,
              file.file_type
            );
            const isMarkedForDeletion = filesToDelete.includes(file.id);
            // Check if file is missing (deleted from remote OR no document ID)
            const isRemoteBackend =
              file.storage_backend === 'paperless' ||
              file.storage_backend === 'papra';
            const isMissing =
              isRemoteBackend &&
              (file.sync_status === 'missing' || syncStatus[file.id] === false);

            // Check if file is still processing (Paperless only - Papra is synchronous)
            const isProcessing =
              file.storage_backend === 'paperless' &&
              file.sync_status === 'processing';

            // Check if file is a duplicate
            const isDuplicate =
              isRemoteBackend && file.sync_status === 'duplicate';

            // Check if file processing failed
            const isFailed = isRemoteBackend && file.sync_status === 'failed';

            // Paperless is still consuming this upload (task known, no document
            // yet). Deleting it cannot remove a document Paperless creates later.
            const hasUnfinishedPaperlessUpload =
              file.storage_backend === 'paperless' &&
              !file.paperless_document_id &&
              !!file.paperless_task_uuid;

            // Check if this is a linked document (not uploaded by us)
            const isLinkedDocument =
              file.file_path &&
              (file.file_path.startsWith('paperless://document/') ||
                file.file_path.startsWith('papra://document/'));

            // Deleting either only removes it from MediKeep; the remote copy stays
            const isUnlinkOnly = isLinkedDocument || file.stored_elsewhere;

            // Remote documents the backend cannot serve (no remote ID yet, or gone)
            let viewUnavailableReason = null;
            if (file.stored_elsewhere) {
              viewUnavailableReason = 'stored_elsewhere';
            } else if (isProcessing) {
              viewUnavailableReason = 'processing';
            } else if (isMissing) {
              viewUnavailableReason = 'missing';
            } else if (
              file.storage_backend === 'paperless' &&
              !file.paperless_document_id
            ) {
              viewUnavailableReason = 'unavailable';
            }

            return (
              <Paper
                key={file.id}
                withBorder
                p="md"
                bg={isMarkedForDeletion ? 'red.0' : 'white'}
                style={{
                  opacity: isMarkedForDeletion ? 0.7 : 1,
                  borderColor: isMarkedForDeletion
                    ? 'var(--mantine-color-red-3)'
                    : undefined,
                }}
              >
                <Group justify="space-between" align="flex-start">
                  <Group gap="md" style={{ flex: 1 }}>
                    <ThemeIcon variant="light" color={color}>
                      <FileIcon size={20} />
                    </ThemeIcon>

                    <Stack gap="xs" style={{ flex: 1 }}>
                      {/* File name and metadata */}
                      <Group gap="md" align="flex-start">
                        <Stack gap={2} style={{ flex: 1 }}>
                          <Group gap="xs" wrap="nowrap">
                            <Text
                              fw={500}
                              size="sm"
                              c={isMissing ? 'red' : undefined}
                              style={{
                                textDecoration: isMissing
                                  ? 'line-through'
                                  : 'none',
                                flex: 1,
                              }}
                            >
                              {file.file_name}
                            </Text>
                            {isMissing && (
                              <Badge
                                color="red"
                                variant="light"
                                size="xs"
                                leftSection={<IconAlertTriangle size={10} />}
                                title="This document is missing from Paperless"
                              >
                                {t('fileList.statusMissing')}
                              </Badge>
                            )}
                            {isProcessing && (
                              <Badge
                                color="orange"
                                variant="light"
                                size="xs"
                                leftSection={<IconClock size={10} />}
                                title="Document is being processed by Paperless"
                              >
                                {t('fileList.statusProcessing')}
                              </Badge>
                            )}
                            {isDuplicate && (
                              <Badge
                                color="yellow"
                                variant="light"
                                size="xs"
                                leftSection={<IconCopy size={10} />}
                                title="Document was detected as a duplicate in Paperless"
                              >
                                {t('fileList.statusDuplicate')}
                              </Badge>
                            )}
                            {isFailed && (
                              <Badge
                                color="red"
                                variant="light"
                                size="xs"
                                leftSection={<IconX size={10} />}
                              >
                                {t('fileList.statusFailed')}
                              </Badge>
                            )}
                          </Group>
                          <Group gap="md">
                            <Text size="xs" c="dimmed">
                              {formatFileSize(file.file_size)}
                            </Text>

                            {/* Storage Backend Badge */}
                            {(() => {
                              const storageInfo = getStorageBackendInfo(
                                file.storage_backend
                              );
                              return (
                                <Badge
                                  variant="light"
                                  color={storageInfo.color}
                                  size="xs"
                                  leftSection={<storageInfo.icon size={10} />}
                                  title={storageInfo.description}
                                >
                                  {storageInfo.label}
                                </Badge>
                              );
                            })()}

                            {file.file_type && (
                              <Badge variant="light" color="gray" size="xs">
                                {file.file_type}
                              </Badge>
                            )}
                            {file.uploaded_at && (
                              <Text size="xs" c="dimmed">
                                {formatDate(file.uploaded_at)}
                              </Text>
                            )}
                          </Group>
                        </Stack>

                        {isMarkedForDeletion && (
                          <Badge color="red" size="sm">
                            {t('fileList.markedForDeletion')}
                          </Badge>
                        )}
                      </Group>

                      {isMarkedForDeletion && hasUnfinishedPaperlessUpload && (
                        <Group gap={6} wrap="nowrap" align="flex-start">
                          <IconAlertTriangle
                            size={14}
                            color="var(--mantine-color-orange-6)"
                            style={{ flexShrink: 0, marginTop: 2 }}
                          />
                          <Text size="xs">
                            {t('fileList.deleteUnfinishedPaperlessWarning')}
                          </Text>
                        </Group>
                      )}

                      {/* Description */}
                      {showDescriptions && file.description && (
                        <>
                          <Divider />
                          <Text size="sm" c="dimmed" fs="italic">
                            {file.description}
                          </Text>
                        </>
                      )}
                    </Stack>
                  </Group>

                  {/* Actions */}
                  {showActions && (
                    <Group gap="xs" style={{ flexShrink: 0 }}>
                      {onView &&
                        isFileViewable(file.file_name, file.file_type) && (
                          <ActionIcon
                            variant="light"
                            color="green"
                            onClick={() =>
                              handleViewClick(file, viewUnavailableReason)
                            }
                            title="View file in new tab"
                          >
                            <IconEye size={16} />
                          </ActionIcon>
                        )}

                      {onDownload && (
                        <ActionIcon
                          variant="light"
                          color="blue"
                          onClick={() => handleDownloadClick(file)}
                          title={t('fileList.downloadFile')}
                        >
                          <IconDownload size={16} />
                        </ActionIcon>
                      )}

                      {onPreview && (
                        <ActionIcon
                          variant="light"
                          color="orange"
                          onClick={() => onPreview(file)}
                          title="Preview file"
                        >
                          <IconFile size={16} />
                        </ActionIcon>
                      )}

                      {onConvertToImaging &&
                        !isMarkedForDeletion &&
                        !file.stored_elsewhere &&
                        isImagingAttachment(file.file_name) && (
                          <ActionIcon
                            variant="light"
                            color="grape"
                            onClick={() => onConvertToImaging(file)}
                            title={t(
                              'fileList.convertToImaging',
                              'Make an imaging study'
                            )}
                            aria-label={t(
                              'fileList.convertToImaging',
                              'Make an imaging study'
                            )}
                          >
                            <IconBodyScan size={16} />
                          </ActionIcon>
                        )}

                      {onDelete && !isMarkedForDeletion && (
                        <ActionIcon
                          variant="light"
                          color={isUnlinkOnly ? 'blue' : 'red'}
                          onClick={() => onDelete(file.id)}
                          title={
                            isUnlinkOnly
                              ? t('fileList.unlinkDocument')
                              : t('fileList.deleteFile')
                          }
                        >
                          {isUnlinkOnly ? (
                            <IconUnlink size={16} />
                          ) : (
                            <IconTrash size={16} />
                          )}
                        </ActionIcon>
                      )}

                      {onRestore && isMarkedForDeletion && (
                        <ActionIcon
                          variant="light"
                          color="green"
                          onClick={() => onRestore(file.id)}
                          title="Restore file"
                        >
                          <IconRestore size={16} />
                        </ActionIcon>
                      )}
                    </Group>
                  )}
                </Group>
              </Paper>
            );
          })
        )}
      </Stack>

      {/* Summary */}
      {processedFiles.length > 0 && (
        <Paper withBorder p="sm" bg="var(--color-bg-secondary)">
          <Group justify="space-between">
            <Text size="sm" c="dimmed">
              {t('fileList.showingFiles', {
                showing: processedFiles.length,
                total: files.length,
              })}
            </Text>
            {filesToDelete.length > 0 && (
              <Text size="sm" c="red">
                {t('fileList.markedCount', { count: filesToDelete.length })}
              </Text>
            )}
          </Group>
        </Paper>
      )}
    </Stack>
  );
};

export default FileList;
