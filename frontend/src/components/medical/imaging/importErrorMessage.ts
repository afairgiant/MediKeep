import type { TFunction } from 'i18next';
import type { ImportError } from './useImagingImport';

/** The message to show for a failed import. */
export const importErrorMessage = (
  importError: ImportError | null,
  t: TFunction<['imaging', 'shared']>
): string => {
  switch (importError?.kind) {
    case 'network':
      return t(
        'import.networkError',
        'The upload could not reach the server. Check your connection and try again.'
      );
    case 'tooLarge':
      return t(
        'import.serverTooLarge',
        "This file is larger than the server's import limit."
      );
    case 'busy':
      return t(
        'import.busy',
        'Another import or a backup restore is running. Try again when it finishes.'
      );
    case 'rateLimited':
      return t(
        'import.rateLimited',
        'Too many imports in the last hour. Try again later.'
      );
    case 'lost':
      return t(
        'import.lost',
        'The server no longer has this import. Check the list; it may have finished.'
      );
    case 'pollFailed':
      return t(
        'import.pollFailed',
        'Lost contact with the server. The import may still finish; check the list in a few minutes.'
      );
    default:
      return importError?.detail || t('import.failed', 'The import failed.');
  }
};
