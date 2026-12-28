// The range the server accepts for a stored BMI
const BMI_MIN = 10;
const BMI_MAX = 100;

interface BmiReading {
  weight?: number | null;
  bmi?: number | null;
  bmi_height?: number | null;
}

// Rounds as the server's Python round() does: an exact tie goes to the even digit
const roundToTenth = (value: number): number => {
  const isTie = Math.abs((value * 4) % 2) === 1;
  return isTie ? (Math.round(value * 5) * 2) / 10 : Number(value.toFixed(1));
};

/** BMI from pounds and inches to one decimal; null when it cannot be a real BMI. */
export const calculateBmi = (
  weightLbs?: number | null,
  heightInches?: number | null
): number | null => {
  if (!weightLbs || !heightInches || weightLbs <= 0 || heightInches <= 0) {
    return null;
  }
  const bmi = roundToTenth((weightLbs / (heightInches * heightInches)) * 703);
  return bmi >= BMI_MIN && bmi <= BMI_MAX ? bmi : null;
};

/** A reading's BMI: the stored one, else one from the height the server chose for it. */
export const getReadingBmi = (reading: BmiReading): number | null => {
  if (!reading.weight) return null;
  return reading.bmi ?? calculateBmi(reading.weight, reading.bmi_height);
};
