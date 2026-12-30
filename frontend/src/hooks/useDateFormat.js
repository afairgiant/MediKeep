/**
 * Custom hook for date formatting with user preferences
 * Provides formatting functions that automatically use the user's preferred date format
 */

import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import dayjs from 'dayjs';
import { useUserPreferences } from '../contexts/UserPreferencesContext';
import {
  formatDateWithPreference,
  formatDateLong,
  formatDateTimeWithPreference,
  getLocaleForFormat,
  getDateFormatLabel,
  getDateFormatExample,
} from '../utils/dateFormatUtils';
import { timezoneService } from '../services/timezoneService';
import {
  formatDateTimeForInputWithPreference,
  getDateTimePlaceholder,
  getDateParseFormats,
} from '../utils/dateUtils';
import {
  DATE_FORMAT_OPTIONS,
  DEFAULT_DATE_FORMAT,
  getIntlLocale,
} from '../utils/constants';

/**
 * Hook that provides date formatting functions using user's preferred format
 * @returns {Object} Date formatting utilities
 */
export const useDateFormat = () => {
  const { dateFormat } = useUserPreferences();
  // useSuspense: false — we only read i18n.language for locale mapping, not translated strings,
  // so this hook should not trigger Suspense boundaries during language changes.
  const { i18n } = useTranslation(undefined, { useSuspense: false });
  const effectiveFormat = dateFormat || DEFAULT_DATE_FORMAT;

  const displayLocale = getIntlLocale(i18n.language);

  const formatDate = useCallback(
    (dateValue, options = {}) => {
      return formatDateWithPreference(dateValue, effectiveFormat, options);
    },
    [effectiveFormat]
  );

  const formatDateWithTime = useCallback(
    (dateValue, options = {}) => {
      return formatDateWithPreference(dateValue, effectiveFormat, {
        timezone: timezoneService.getTimezone(),
        ...options,
        includeTime: true,
      });
    },
    [effectiveFormat]
  );

  const formatDateTime = useCallback(
    (dateValue, options = {}) => {
      return formatDateTimeWithPreference(dateValue, effectiveFormat, {
        timezone: timezoneService.getTimezone(),
        ...options,
      });
    },
    [effectiveFormat]
  );

  // For audit and admin screens: the time in the viewer's own zone, with the
  // zone named so that it cannot be read as another one.
  const formatViewerDateTime = useCallback(
    (dateValue, options = {}) => {
      return formatDateTimeWithPreference(dateValue, effectiveFormat, {
        timezone: timezoneService.getViewerTimezone(),
        includeTimezone: true,
        ...options,
      });
    },
    [effectiveFormat]
  );

  const formatLongDate = useCallback(
    (dateValue, longMonth = false) => {
      return formatDateLong(dateValue, effectiveFormat, {
        longMonth,
        displayLocale,
      });
    },
    [effectiveFormat, displayLocale]
  );

  const locale = useMemo(
    () => getLocaleForFormat(effectiveFormat),
    [effectiveFormat]
  );

  const formatLabel = useMemo(
    () => getDateFormatLabel(effectiveFormat),
    [effectiveFormat]
  );

  const formatExample = useMemo(
    () => getDateFormatExample(effectiveFormat),
    [effectiveFormat]
  );

  // Format datetime for input fields (respects user's date format preference)
  const formatDateTimeInput = useCallback(
    (dateValue, includeSeconds = false) => {
      return formatDateTimeForInputWithPreference(
        dateValue,
        effectiveFormat,
        includeSeconds
      );
    },
    [effectiveFormat]
  );

  // Get placeholder text for datetime input based on user's format preference
  const dateTimePlaceholder = useMemo(
    () => getDateTimePlaceholder(effectiveFormat),
    [effectiveFormat]
  );

  // Date-only input format pattern (e.g., "MM/DD/YYYY") for DateInput valueFormat/placeholder
  const dateInputFormat = useMemo(
    () =>
      DATE_FORMAT_OPTIONS[effectiveFormat]?.pattern ||
      DATE_FORMAT_OPTIONS[DEFAULT_DATE_FORMAT].pattern,
    [effectiveFormat]
  );

  // Custom parser for Mantine DateInput: slash separators for mdy/dmy, dash for ymd.
  // Accepts single-digit day/month variants (e.g. 5/1/2026) in addition to zero-padded.
  const dateParser = useCallback(
    (value) => {
      if (!value) return undefined;
      const formats = getDateParseFormats(effectiveFormat);
      for (const fmt of formats) {
        const parsed = dayjs(value, fmt, true);
        if (parsed.isValid()) return parsed.toDate();
      }
      return undefined;
    },
    [effectiveFormat]
  );

  return {
    formatDate,
    formatDateWithTime,
    formatDateTime,
    formatViewerDateTime,
    formatLongDate,
    formatDateTimeInput,
    dateFormat: effectiveFormat,
    dateInputFormat,
    dateParser,
    locale,
    formatLabel,
    formatExample,
    dateTimePlaceholder,
    formatOptions: DATE_FORMAT_OPTIONS,
  };
};

export default useDateFormat;
