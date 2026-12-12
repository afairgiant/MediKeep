import { timezoneService } from '../../../services/timezoneService';

const HAS_ZONE = /(z|[+-]\d{2}:?\d{2})$/i;

/**
 * The server sends UTC, often without saying so, and a browser would read that
 * as local time.
 */
export const asUtc = (value: string): string =>
  HAS_ZONE.test(value) ? value : `${value}Z`;

/** A server timestamp, to the second, in the user's time zone. */
export const formatUtcDateTime = (value: string): string => {
  const date = new Date(asUtc(value));
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    timeZone: timezoneService.getTimezone(),
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    timeZoneName: 'short',
  });
};
