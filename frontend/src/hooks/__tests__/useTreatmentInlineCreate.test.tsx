import { vi } from 'vitest';
import { renderHook } from '@testing-library/react';

const mocks = vi.hoisted(() => ({
  open: vi.fn(),
  subDialog: null as unknown,
}));

vi.mock('../../contexts/InlineCreateContext', () => ({
  useInlineCreate: () => ({ open: mocks.open }),
}));
vi.mock('../../contexts/SubDialogContext', () => ({
  useSubDialog: () => mocks.subDialog,
}));
vi.mock('../usePatientPermissions', () => ({
  usePatientPermissions: () => ({ canCreate: true }),
}));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock('../../components/shared/LinkedRecordsSection', () => ({
  ADD_LABEL_KEYS: { visits: 'add.visit', medications: 'add.medication' },
}));

import { useTreatmentInlineCreate } from '../useTreatmentInlineCreate';

const onCreated = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  mocks.subDialog = null;
});

describe('useTreatmentInlineCreate', () => {
  it("opens the create dialog with the treatment form's values, read at click time", () => {
    const { result, rerender } = renderHook(
      ({ form }: { form: object }) =>
        useTreatmentInlineCreate({
          createType: 'visits',
          patientId: 7,
          parentForm: form,
          onCreated,
        }),
      {
        initialProps: {
          form: {
            practitioner_id: '3',
            description: 'Old',
            tags: [],
          } as object,
        },
      }
    );

    // The user edits the treatment before clicking Add
    rerender({
      form: { practitioner_id: '5', description: 'Physio', tags: ['knee'] },
    });
    result.current.onCreateNew?.();

    expect(mocks.open).toHaveBeenCalledWith('visits', {
      patientId: 7,
      prefill: { practitionerId: '5', planText: 'Physio', tags: ['knee'] },
      onCreated,
    });
  });

  it('opens without a prefill when no form values are given', () => {
    const { result } = renderHook(() =>
      useTreatmentInlineCreate({
        createType: 'medications',
        patientId: 7,
        onCreated,
      })
    );
    result.current.onCreateNew?.();

    expect(mocks.open).toHaveBeenCalledWith('medications', {
      patientId: 7,
      prefill: undefined,
      onCreated,
    });
  });

  it('offers no Add button inside a sub-dialog', () => {
    mocks.subDialog = { zIndex: 2050 };
    const { result } = renderHook(() =>
      useTreatmentInlineCreate({
        createType: 'visits',
        patientId: 7,
        parentForm: {},
        onCreated,
      })
    );
    expect(result.current).toEqual({});
  });
});
