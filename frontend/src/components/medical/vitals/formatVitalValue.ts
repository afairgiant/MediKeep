import { VitalType } from './types';

// Decimals an average keeps, matching the averaged rows of the vitals table
const AVERAGE_DECIMALS: Record<VitalType, number> = {
  blood_pressure: 0,
  heart_rate: 0,
  temperature: 1,
  weight: 1,
  oxygen_saturation: 0,
  respiratory_rate: 0,
  blood_glucose: 0,
  a1c: 1,
  bmi: 1,
};

// Rounds as the vitals table does: toFixed would turn an average of 5.85 into 5.8
const roundTo = (value: number, decimals: number): string => {
  const factor = 10 ** decimals;
  return String(Math.round(value * factor) / factor);
};

/** A measured value (latest, min, max): shown as recorded, without float noise. */
export const formatReading = (value: number): string => roundTo(value, 2);

/** An average of readings, rounded to the precision that suits the vital. */
export const formatAverage = (value: number, vitalType: VitalType): string =>
  roundTo(value, AVERAGE_DECIMALS[vitalType]);
