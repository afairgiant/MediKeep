import { useState, type ComponentType } from 'react';
import { vi } from 'vitest';
import userEvent from '@testing-library/user-event';

/**
 * @jest-environment jsdom
 */
import render, { screen, fireEvent } from '../../../../test-utils/render';
import '@testing-library/jest-dom';
import TreatmentFormWrapper from '../TreatmentFormWrapper';
import { notifications } from '@mantine/notifications';
import { apiService } from '../../../../services/api';

// Paths are relative to this test file (src/components/medical/treatments/__tests__/)

vi.mock('../../practitioners/PractitionerSelectWithCreate', () => ({
  default: ({
    value,
    onChange,
    label,
    placeholder,
  }: {
    value: string | null;
    onChange: (_v: string | null) => void;
    label: string;
    placeholder?: string;
  }) => (
    <div data-testid="practitioner-select-with-create">
      <label htmlFor="mock-practitioner-select">{label}</label>
      <select
        id="mock-practitioner-select"
        value={value ?? ''}
        onChange={e => onChange(e.target.value || null)}
        placeholder={placeholder}
      >
        <option value="">--</option>
        <option value="1">Dr. Smith - Surgery</option>
        <option value="2">Dr. Johnson - Cardiology</option>
      </select>
    </div>
  ),
}));

vi.mock('../../../shared/DocumentManagerWithProgress', () => ({
  default: () => <div data-testid="document-manager" />,
}));

vi.mock('../TreatmentRelationshipsManager', () => ({
  default: (props: { activeSection?: string; treatmentId?: number }) => (
    <div
      data-testid="treatment-relationships-manager"
      data-section={props.activeSection}
      data-treatment-id={props.treatmentId}
    />
  ),
}));

type PendingRelationships = Record<string, { id: number }[]>;

vi.mock('../TreatmentPlanSetup', () => ({
  default: (props: {
    activeSection?: string;
    onRelationshipsChange: (
      _update: (_prev: PendingRelationships) => PendingRelationships
    ) => void;
  }) => {
    const pick = (key: string, id: number) => () =>
      props.onRelationshipsChange(prev => ({ ...prev, [key]: [{ id }] }));
    return (
      <div
        data-testid="treatment-plan-setup"
        data-section={props.activeSection}
      >
        <button type="button" onClick={pick('medications', 5)}>
          pick-medication
        </button>
        <button type="button" onClick={pick('encounters', 6)}>
          pick-visit
        </button>
      </div>
    );
  },
}));

vi.mock('../../../services/api', () => ({
  apiService: {
    linkTreatmentMedication: vi.fn(),
    linkTreatmentEncounter: vi.fn(),
    linkTreatmentLabResult: vi.fn(),
    linkTreatmentEquipment: vi.fn(),
  },
}));

vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    dateInputFormat: 'MM/DD/YYYY',
    dateParser: (s: string) => new Date(s),
  }),
}));

vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), debug: vi.fn(), warn: vi.fn() },
}));

const defaultProps = {
  isOpen: true,
  onClose: vi.fn(),
  title: 'Add New Treatment',
  formData: {
    treatment_name: '',
    treatment_type: '',
    status: '',
    condition_id: '',
    practitioner_id: '',
    start_date: '',
    end_date: '',
    dosage: '',
    frequency: '',
    description: '',
    notes: '',
    tags: [],
    mode: 'simple',
  },
  onInputChange: vi.fn(),
  onSubmit: vi.fn().mockResolvedValue({}),
  conditionsOptions: [],
  practitionersOptions: [
    { id: 1, name: 'Dr. Smith', specialty: 'Surgery' },
    { id: 2, name: 'Dr. Johnson', specialty: 'Cardiology' },
  ],
  isLoading: false,
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe('TreatmentFormWrapper', () => {
  describe('Rendering', () => {
    test('renders form modal when open', () => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      expect(screen.getByText('Add New Treatment')).toBeInTheDocument();
    });

    test('does not render when closed', () => {
      render(<TreatmentFormWrapper {...defaultProps} isOpen={false} />);
      expect(screen.queryByText('Add New Treatment')).not.toBeInTheDocument();
    });

    test('renders PractitionerSelectWithCreate for the practitioner field', () => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      expect(
        screen.getByTestId('practitioner-select-with-create')
      ).toBeInTheDocument();
    });

    test('renders required treatment name field', () => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      expect(
        screen.getByPlaceholderText(/Enter treatment name/i)
      ).toBeInTheDocument();
    });
  });

  describe('Form Interactions', () => {
    test('calls onInputChange when practitioner is selected', () => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      const container = screen.getByTestId('practitioner-select-with-create');
      const select = container.querySelector('select')!;
      fireEvent.change(select, { target: { value: '1' } });
      expect(defaultProps.onInputChange).toHaveBeenCalledWith({
        target: { name: 'practitioner_id', value: '1' },
      });
    });

    test('edits care setting, location and expected outcome as their own fields, not the treatment type', () => {
      render(
        <TreatmentFormWrapper
          {...defaultProps}
          formData={{
            ...defaultProps.formData,
            treatment_category: 'Outpatient',
            location: 'City Clinic',
            outcome: 'Full range of motion',
          }}
        />
      );

      expect(screen.getByLabelText('Care Setting')).toHaveValue('Outpatient');
      expect(screen.getByLabelText('Location')).toHaveValue('City Clinic');
      expect(screen.getByLabelText('Expected Outcome')).toHaveValue(
        'Full range of motion'
      );

      fireEvent.change(screen.getByLabelText('Care Setting'), {
        target: { value: 'Inpatient' },
      });
      fireEvent.change(screen.getByLabelText('Location'), {
        target: { value: '' },
      });
      fireEvent.change(screen.getByLabelText('Expected Outcome'), {
        target: { value: 'Walks unaided' },
      });

      expect(defaultProps.onInputChange).toHaveBeenCalledWith({
        target: { name: 'treatment_category', value: 'Inpatient' },
      });
      expect(defaultProps.onInputChange).toHaveBeenCalledWith({
        target: { name: 'location', value: '' },
      });
      expect(defaultProps.onInputChange).toHaveBeenCalledWith({
        target: { name: 'outcome', value: 'Walks unaided' },
      });
    });

    test('saves On-Hold as on_hold, the status the API accepts', async () => {
      const user = userEvent.setup();
      render(<TreatmentFormWrapper {...defaultProps} />);

      await user.click(screen.getByRole('textbox', { name: 'Status' }));
      await user.click(
        await screen.findByRole('option', { name: 'On-Hold', hidden: true })
      );

      expect(defaultProps.onInputChange).toHaveBeenCalledWith({
        target: { name: 'status', value: 'on_hold' },
      });
    });

    test('calls onClose when cancel button is clicked', () => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      const cancelButton = screen.getByRole('button', { name: /cancel/i });
      fireEvent.click(cancelButton);
      expect(defaultProps.onClose).toHaveBeenCalled();
    });
  });

  describe('Data Population', () => {
    test('passes existing practitioner_id as string to PractitionerSelectWithCreate', () => {
      render(
        <TreatmentFormWrapper
          {...defaultProps}
          formData={{ ...defaultProps.formData, practitioner_id: 2 }}
        />
      );
      const container = screen.getByTestId('practitioner-select-with-create');
      const select = container.querySelector('select') as HTMLSelectElement;
      expect(select.value).toBe('2');
    });

    test('handles empty practitionersOptions gracefully', () => {
      render(
        <TreatmentFormWrapper {...defaultProps} practitionersOptions={[]} />
      );
      expect(
        screen.getByTestId('practitioner-select-with-create')
      ).toBeInTheDocument();
    });
  });
});

describe('TreatmentFormWrapper - Visits tab in both modes', () => {
  const advancedProps = {
    ...defaultProps,
    formData: { ...defaultProps.formData, mode: 'advanced' },
  };
  const tabNames = () => screen.getAllByRole('tab').map(t => t.textContent);
  const linkSpies: Array<{ mockRestore: () => void }> = [];
  // A saved treatment with one visit, lab result and piece of equipment
  const mockSavedLinks = () => {
    for (const method of [
      'getTreatmentMedications',
      'getTreatmentEncounters',
      'getTreatmentLabResults',
      'getTreatmentEquipment',
    ] as const) {
      linkSpies.push(
        vi.spyOn(apiService, method).mockResolvedValue([{ id: 1 }])
      );
    }
    linkSpies.push(
      vi.spyOn(apiService, 'getRecordLinks').mockResolvedValue([])
    );
  };
  afterEach(() => {
    linkSpies.splice(0).forEach(created => created.mockRestore());
  });
  const visitsTab = () =>
    screen.getByRole('tab', { name: /shared:tabs.visits/ });
  // A new treatment shows only link tabs that hold links; the rest sit in the Link menu
  const linkMenuButton = () =>
    screen
      .getAllByRole('button', { name: 'common:buttons.link' })
      .find(button => button.hasAttribute('aria-haspopup')) as HTMLElement;
  const revealTab = async (name: RegExp) => {
    const user = userEvent.setup();
    await user.click(linkMenuButton());
    await user.click(
      await screen.findByRole('menuitem', { name, hidden: true })
    );
    return user;
  };

  test('Simple mode starts with no link tabs; the Link menu offers Visits, Lab Results and Equipment (not Medications)', async () => {
    render(<TreatmentFormWrapper {...defaultProps} />);
    expect(
      screen.queryByRole('tab', { name: /shared:tabs.visits/ })
    ).toBeNull();
    expect(tabNames().join('|')).not.toMatch(
      /medications|medical_equipment|lab_results/
    );

    await userEvent.click(linkMenuButton());
    expect(
      (await screen.findAllByRole('menuitem', { hidden: true })).map(
        item => item.textContent
      )
    ).toEqual([
      'shared:tabs.visits',
      'shared:categories.lab_results',
      'shared:categories.medical_equipment',
      'shared:categories.injuries',
      'shared:categories.symptoms',
    ]);
  });

  test.each([
    ['Lab Results', /shared:categories.lab_results/, 'labs'],
    ['Medical Equipment', /shared:categories.medical_equipment/, 'equipment'],
  ])(
    'Simple mode: picking %s from the Link menu opens its section',
    async (_name, menuName, section) => {
      render(<TreatmentFormWrapper {...defaultProps} />);
      await revealTab(menuName);
      expect(await screen.findByTestId('treatment-plan-setup')).toHaveAttribute(
        'data-section',
        section
      );
      // The tab shows (with no links yet) while it is open
      expect(
        screen.getByRole('tab', { name: new RegExp(`${menuName.source}.*`) })
      ).toHaveAttribute('aria-selected', 'true');
    }
  );

  test('Simple mode edit shows all three link tabs, each with its own section', async () => {
    mockSavedLinks();
    render(
      <TreatmentFormWrapper
        {...defaultProps}
        editingTreatment={{ id: 42, patient_id: 7 }}
      />
    );
    await screen.findByRole('tab', { name: /lab_results/ });
    expect(tabNames().join('|')).toMatch(/medical_equipment/);
    expect(tabNames().join('|')).not.toMatch(/medications/);

    fireEvent.click(screen.getByRole('tab', { name: /lab_results/ }));
    expect(
      await screen.findByTestId('treatment-relationships-manager')
    ).toHaveAttribute('data-section', 'labs');
    fireEvent.click(screen.getByRole('tab', { name: /medical_equipment/ }));
    expect(
      await screen.findByTestId('treatment-relationships-manager')
    ).toHaveAttribute('data-section', 'equipment');
  });

  test('Simple mode loads the relationship content only when Visits is opened', async () => {
    render(<TreatmentFormWrapper {...defaultProps} />);
    expect(screen.queryByTestId('treatment-plan-setup')).toBeNull();
    expect(screen.queryByTestId('treatment-relationships-manager')).toBeNull();

    await revealTab(/shared:tabs.visits/);
    expect(await screen.findByTestId('treatment-plan-setup')).toHaveAttribute(
      'data-section',
      'encounters'
    );
  });

  test('Simple mode edit uses the saved treatment and shows only the visits section', async () => {
    mockSavedLinks();
    render(
      <TreatmentFormWrapper
        {...defaultProps}
        editingTreatment={{ id: 42, patient_id: 7 }}
      />
    );
    fireEvent.click(
      await screen.findByRole('tab', { name: /shared:tabs.visits/ })
    );
    const manager = await screen.findByTestId(
      'treatment-relationships-manager'
    );
    expect(manager).toHaveAttribute('data-section', 'encounters');
    expect(manager).toHaveAttribute('data-treatment-id', '42');
  });

  test('Treatment Plan mode offers every relationship type in the Link menu and mounts content up front', async () => {
    render(<TreatmentFormWrapper {...advancedProps} />);
    expect(screen.getByTestId('treatment-plan-setup')).toBeInTheDocument();
    expect(tabNames().join('|')).not.toMatch(
      /medications|medical_equipment|lab_results|visits/
    );

    await userEvent.click(linkMenuButton());
    expect(
      (await screen.findAllByRole('menuitem', { hidden: true })).map(
        item => item.textContent
      )
    ).toEqual([
      'shared:categories.medications',
      'shared:tabs.visits',
      'shared:categories.lab_results',
      'shared:categories.medical_equipment',
      'shared:categories.injuries',
      'shared:categories.symptoms',
    ]);
  });

  test('switching to Simple mode keeps the Visits, Lab Results and Equipment tabs but leaves Medications', async () => {
    const Stateful = () => {
      const [mode, setMode] = useState('advanced');
      return (
        <TreatmentFormWrapper
          {...defaultProps}
          formData={{ ...defaultProps.formData, mode }}
          onInputChange={(e: { target: { name: string; value: string } }) => {
            if (e.target.name === 'mode') setMode(e.target.value);
          }}
        />
      );
    };

    // From the Visits tab: stays on Visits after switching to Simple
    const { unmount } = render(<Stateful />);
    await revealTab(/shared:tabs.visits/);
    fireEvent.click(screen.getByText('Simple'));
    expect(visitsTab()).toHaveAttribute('aria-selected', 'true');
    unmount();

    // From the Lab Results tab: stays on it after switching to Simple
    const { unmount: unmountLabs } = render(<Stateful />);
    await revealTab(/shared:categories.lab_results/);
    fireEvent.click(screen.getByText('Simple'));
    expect(
      screen.getByRole('tab', { name: /shared:categories.lab_results/ })
    ).toHaveAttribute('aria-selected', 'true');
    unmountLabs();

    // From the Medications tab: falls back to Basic Info
    render(<Stateful />);
    await revealTab(/shared:categories.medications/);
    fireEvent.click(screen.getByText('Simple'));
    expect(
      screen.getByRole('tab', { name: /shared:tabs.basicInfo|Basic Info/ })
    ).toHaveAttribute('aria-selected', 'true');
  });

  test('an injury picked for a new treatment survives a mode switch and is linked on save', async () => {
    const candidates = vi
      .spyOn(apiService, 'getPatientInjuries')
      .mockResolvedValue([{ id: 8, injury_name: 'Sprained ankle' }]);
    const createLink = vi
      .spyOn(apiService, 'createInjuryLink')
      .mockResolvedValue({});
    const onSubmit = vi.fn().mockResolvedValue({ id: 99 });
    const Stateful = () => {
      const [mode, setMode] = useState('simple');
      return (
        <TreatmentFormWrapper
          {...defaultProps}
          patientId={1}
          onSubmit={onSubmit}
          formData={{
            ...defaultProps.formData,
            treatment_name: 'Physiotherapy',
            mode,
          }}
          onInputChange={(e: { target: { name: string; value: string } }) => {
            if (e.target.name === 'mode') setMode(e.target.value);
          }}
        />
      );
    };
    render(<Stateful />);
    const user = await revealTab(/shared:categories.injuries/);
    // The card's own Link button, not the tab bar's menu
    const cardLink = () =>
      screen
        .getAllByRole('button', { name: 'common:buttons.link' })
        .find(button => !button.hasAttribute('aria-haspopup')) as HTMLElement;
    await vi.waitFor(() => expect(cardLink()).toBeEnabled());
    await user.click(cardLink());
    const [picker] = await screen.findAllByLabelText(
      /shared:categories.injuries/,
      { selector: 'input' }
    );
    await user.click(picker);
    await user.click(await screen.findByText(/Sprained ankle/));
    await user.click(
      screen.getByRole('button', {
        name: 'common:visits.relationships.linkSelected',
      })
    );

    const injuriesTab = () =>
      screen.getByRole('tab', { name: /shared:categories.injuries.*1/ });
    fireEvent.click(screen.getByText('Treatment Plan'));
    expect(injuriesTab()).toBeInTheDocument();
    fireEvent.click(screen.getByText('Simple'));
    expect(injuriesTab()).toHaveAttribute('aria-selected', 'true');

    fireEvent.submit(document.querySelector('form') as HTMLFormElement);
    await vi.waitFor(() =>
      expect(createLink).toHaveBeenCalledWith(8, 'treatments', {
        treatment_id: 99,
        relevance_note: null,
      })
    );
    candidates.mockRestore();
    createLink.mockRestore();
  }, 20000);

  test('switching a new treatment to Simple with medications picked asks first, and the medications are not linked', async () => {
    const confirmSpy = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    const linkMedication = vi
      .spyOn(apiService, 'linkTreatmentMedication')
      .mockResolvedValue({});
    const linkEncounter = vi
      .spyOn(apiService, 'linkTreatmentEncounter')
      .mockResolvedValue({});
    const onSubmit = vi.fn().mockResolvedValue({ id: 99 });
    const Stateful = () => {
      const [mode, setMode] = useState('advanced');
      return (
        <TreatmentFormWrapper
          {...defaultProps}
          onSubmit={onSubmit}
          formData={{
            ...defaultProps.formData,
            treatment_name: 'Physiotherapy',
            mode,
          }}
          onInputChange={(e: { target: { name: string; value: string } }) => {
            if (e.target.name === 'mode') setMode(e.target.value);
          }}
        />
      );
    };
    try {
      render(<Stateful />);
      fireEvent.click(screen.getByText('pick-medication'));
      fireEvent.click(screen.getByText('pick-visit'));

      // Cancelling keeps Treatment Plan mode
      fireEvent.click(screen.getByText('Simple'));
      expect(confirmSpy).toHaveBeenCalledTimes(1);
      expect(
        screen.getByText(
          'Medication-centric plan with per-medication overrides'
        )
      ).toBeInTheDocument();

      // Confirming switches to Simple and drops the medications, but keeps the visit
      fireEvent.click(screen.getByText('Simple'));
      expect(confirmSpy).toHaveBeenCalledTimes(2);
      expect(
        screen.getByText('Basic tracking with schedule and dosage')
      ).toBeInTheDocument();

      fireEvent.submit(document.querySelector('form') as HTMLFormElement);
      await vi.waitFor(() =>
        expect(linkEncounter).toHaveBeenCalledWith(
          99,
          expect.objectContaining({ encounter_id: 6 })
        )
      );
      expect(linkMedication).not.toHaveBeenCalled();
    } finally {
      confirmSpy.mockRestore();
      linkMedication.mockRestore();
      linkEncounter.mockRestore();
    }
  });
});

describe('TreatmentFormWrapper - Simple mode on a saved treatment plan', () => {
  const spies: Array<{ mockRestore: () => void }> = [];
  const spy = <T extends { mockRestore: () => void }>(created: T): T => {
    spies.push(created);
    return created;
  };
  // The wrapper's props are inferred from its defaults, which has no saved treatment
  const SavedPlanForm = TreatmentFormWrapper as unknown as ComponentType<
    Record<string, unknown>
  >;
  // The form is in Treatment Plan mode; `savedMode` is the mode the server holds
  const savedPlan = (
    onInputChange: ReturnType<typeof vi.fn>,
    savedMode = 'advanced'
  ) => (
    <SavedPlanForm
      {...defaultProps}
      formData={{ ...defaultProps.formData, mode: 'advanced' }}
      onInputChange={onInputChange}
      editingTreatment={{ id: 42, patient_id: 7, mode: savedMode }}
    />
  );
  const mockLinks = (medications: unknown[] | Promise<unknown[]>) => {
    spy(vi.spyOn(apiService, 'getTreatmentMedications')).mockResolvedValue(
      medications
    );
    spy(vi.spyOn(apiService, 'getTreatmentEncounters')).mockResolvedValue([]);
    spy(vi.spyOn(apiService, 'getTreatmentLabResults')).mockResolvedValue([]);
    spy(vi.spyOn(apiService, 'getTreatmentEquipment')).mockResolvedValue([]);
    spy(vi.spyOn(apiService, 'getRecordLinks')).mockResolvedValue([]);
  };

  afterEach(() => {
    spies.splice(0).forEach(created => created.mockRestore());
  });

  test('stays in Treatment Plan mode while medications are linked, and says why', async () => {
    mockLinks([{ id: 1 }, { id: 2 }]);
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const confirmSpy = spy(vi.spyOn(window, 'confirm'));
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange));
    await screen.findByRole('tab', {
      name: /shared:categories.medications.*2/,
    });

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).not.toHaveBeenCalled();
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({
        message: expect.stringContaining('cannot switch to Simple mode'),
      })
    );
  });

  test('switches to Simple mode when no medication is linked', async () => {
    mockLinks([]);
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange));
    // Every count has loaded once the tab bar offers the Link menu
    await screen.findByRole('button', { name: 'common:buttons.link' });

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).toHaveBeenCalledWith({
      target: { name: 'mode', value: 'simple' },
    });
    expect(show).not.toHaveBeenCalled();
  });

  test('stays in Treatment Plan mode while the medication count is loading', async () => {
    mockLinks(new Promise<unknown[]>(() => {}));
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange));
    await vi.waitFor(() =>
      expect(apiService.getTreatmentMedications).toHaveBeenCalled()
    );

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({
        message: expect.stringContaining('Still checking'),
      })
    );
  });

  test('stays in Treatment Plan mode when the medication count failed to load', async () => {
    mockLinks([]);
    vi.mocked(apiService.getTreatmentMedications).mockRejectedValue(
      new Error('network down')
    );
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange));
    // Every count has settled once the tab bar offers the Link menu
    await screen.findByRole('button', { name: 'common:buttons.link' });

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({
        message: expect.stringContaining("Couldn't check"),
      })
    );
  });

  test('a treatment saved as Simple cannot switch back once medications are linked', async () => {
    mockLinks([{ id: 1 }]);
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange, 'simple'));
    await screen.findByRole('tab', {
      name: /shared:categories.medications.*1/,
    });

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).not.toHaveBeenCalled();
    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({
        message: expect.stringContaining('cannot switch to Simple mode'),
      })
    );
  });

  test('a treatment saved as Simple can switch back while the count is unknown', async () => {
    mockLinks(new Promise<unknown[]>(() => {}));
    const show = spy(vi.spyOn(notifications, 'show')).mockReturnValue('id');
    const onInputChange = vi.fn();
    render(savedPlan(onInputChange, 'simple'));

    fireEvent.click(screen.getByText('Simple'));

    expect(onInputChange).toHaveBeenCalledWith({
      target: { name: 'mode', value: 'simple' },
    });
    expect(show).not.toHaveBeenCalled();
  });
});
