/**
 * Labs use different reference ranges, so each reading of a trend has its own.
 * These helpers turn them into the stretches of time that a chart shades.
 */

export interface ReferenceRangePoint {
  timestamp: number;
  refMin?: number | null;
  refMax?: number | null;
}

export interface ReferenceRangeSegment {
  start: number;
  end: number;
  min: number | null;
  max: number | null;
}

/**
 * Split the time between `start` and `end` into one segment per reading. The
 * range changes halfway between two readings, so each reading lies in the
 * segment of its own range. Neighbours with the same range share a segment,
 * and a reading without a range leaves a gap.
 */
export function getReferenceRangeSegments(
  points: ReferenceRangePoint[],
  start: number,
  end: number
): ReferenceRangeSegment[] {
  const sorted = [...points].sort((a, b) => a.timestamp - b.timestamp);
  const segments: ReferenceRangeSegment[] = [];

  sorted.forEach((point, index) => {
    const previous = sorted[index - 1];
    const next = sorted[index + 1];
    const segment = {
      start: previous ? (previous.timestamp + point.timestamp) / 2 : start,
      end: next ? (point.timestamp + next.timestamp) / 2 : end,
      min: point.refMin ?? null,
      max: point.refMax ?? null,
    };
    if (segment.start === segment.end) return;

    const last = segments[segments.length - 1];
    if (last && last.min === segment.min && last.max === segment.max) {
      last.end = segment.end;
    } else {
      segments.push(segment);
    }
  });

  return segments.filter(s => s.min !== null || s.max !== null);
}
