import { describe, it, expect } from 'vitest';
import { getReferenceRangeSegments } from './referenceRangeSegments';

const point = (
  timestamp: number,
  refMin?: number | null,
  refMax?: number | null
) => ({ timestamp, refMin, refMax });

describe('getReferenceRangeSegments', () => {
  it('returns nothing without readings', () => {
    expect(getReferenceRangeSegments([], 0, 100)).toEqual([]);
  });

  it('changes the range halfway between two readings', () => {
    expect(
      getReferenceRangeSegments([point(10, 79, 92), point(30, 80, 98)], 0, 40)
    ).toEqual([
      { start: 0, end: 20, min: 79, max: 92 },
      { start: 20, end: 40, min: 80, max: 98 },
    ]);
  });

  it('joins neighbouring readings with the same range', () => {
    expect(
      getReferenceRangeSegments(
        [point(10, 1, 2), point(20, 1, 2), point(30, 1, 3)],
        0,
        40
      )
    ).toEqual([
      { start: 0, end: 25, min: 1, max: 2 },
      { start: 25, end: 40, min: 1, max: 3 },
    ]);
  });

  it('leaves a gap for a reading without a range', () => {
    expect(
      getReferenceRangeSegments(
        [point(10, 1, 2), point(20), point(30, 1, 2)],
        0,
        40
      )
    ).toEqual([
      { start: 0, end: 15, min: 1, max: 2 },
      { start: 25, end: 40, min: 1, max: 2 },
    ]);
  });

  it('keeps a limit of 0 and an open side', () => {
    expect(getReferenceRangeSegments([point(10, 0, null)], 0, 20)).toEqual([
      { start: 0, end: 20, min: 0, max: null },
    ]);
  });

  it('sorts the readings and skips a segment without width', () => {
    expect(
      getReferenceRangeSegments(
        [point(30, 5, 6), point(10, 1, 2), point(10, 2, 3), point(10, 3, 4)],
        0,
        40
      )
    ).toEqual([
      { start: 0, end: 10, min: 1, max: 2 },
      { start: 10, end: 20, min: 3, max: 4 },
      { start: 20, end: 40, min: 5, max: 6 },
    ]);
  });
});
