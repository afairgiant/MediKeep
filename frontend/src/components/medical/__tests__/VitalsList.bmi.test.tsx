import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import render from '../../../test-utils/render';
import VitalsList from '../VitalsList';

vi.mock('../../../contexts/UserPreferencesContext', async importOriginal => ({
  ...(await importOriginal<
    typeof import('../../../contexts/UserPreferencesContext')
  >()),
  useUserPreferences: () => ({ unitSystem: 'imperial' }),
}));

describe('VitalsList BMI', () => {
  it('shows a BMI for a reading without a recorded height', () => {
    render(
      <VitalsList
        patientId={1}
        vitalsData={[
          {
            id: 1,
            patient_id: 1,
            recorded_date: '2005-02-23T12:00:00Z',
            weight: 50,
            height: null,
            bmi: null,
            bmi_height: 48,
          },
        ]}
        onEdit={vi.fn()}
        onDelete={vi.fn()}
        onView={vi.fn()}
        loading={false}
      />
    );

    expect(screen.getByText('15.3')).toBeInTheDocument();
  });
});
