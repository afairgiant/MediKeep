// The range the server accepts for a stored BMI
const BMI_MIN = 10;
const BMI_MAX = 100;

interface BmiReading {
  weight?: number | null;
  bmi?: number | null;
  bmi_height?: number | null;
}

/** BMI from pounds and inches to one decimal; null when it cannot be a real BMI. */
export const calculateBmi = (
  weightLbs?: number | null,
  heightInches?: number | null
): number | null => {
  if (!weightLbs || !heightInches || weightLbs <= 0 || heightInches <= 0) {
    return null;
  }
  const bmi =
    Math.round((weightLbs / (heightInches * heightInches)) * 703 * 10) / 10;
  return bmi >= BMI_MIN && bmi <= BMI_MAX ? bmi : null;
};

/** A reading's BMI: the stored one, else one from the height the server chose for it. */
export const getReadingBmi = (reading: BmiReading): number | null => {
  if (!reading.weight) return null;
  return reading.bmi ?? calculateBmi(reading.weight, reading.bmi_height);
};
