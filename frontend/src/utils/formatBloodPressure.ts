const NOT_RECORDED = '—';

/**
 * A blood pressure as "120/80". A value that was not recorded shows as a dash
 * ("130/—"), and `empty` is returned when neither was.
 */
export function formatBloodPressure(
  systolic: number | null | undefined,
  diastolic: number | null | undefined,
  empty: string
): string {
  if (systolic == null && diastolic == null) return empty;
  return `${systolic ?? NOT_RECORDED}/${diastolic ?? NOT_RECORDED}`;
}
