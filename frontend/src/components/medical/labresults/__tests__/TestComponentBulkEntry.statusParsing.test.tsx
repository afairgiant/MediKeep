import { vi } from 'vitest';
import render, {
  screen,
  fireEvent,
  waitFor,
} from '../../../../test-utils/render';
import { notifications } from '@mantine/notifications';
import '@testing-library/jest-dom';
import TestComponentBulkEntry from '../TestComponentBulkEntry';
import { apiService } from '../../../../services/api';
import { labTestComponentApi } from '../../../../services/api/labTestComponentApi';

vi.mock('../../../../services/api', () => ({
  apiService: { put: vi.fn(), post: vi.fn() },
}));
vi.mock(
  '../../../../services/api/labTestComponentApi',
  async importOriginal => ({
    ...(await importOriginal<
      typeof import('../../../../services/api/labTestComponentApi')
    >()),
    labTestComponentApi: { createBulkForLabResult: vi.fn() },
  })
);
vi.mock('../../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    dateInputFormat: 'MM/DD/YYYY',
    dateParser: (s: string) => new Date(s),
  }),
}));
vi.mock('../../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), debug: vi.fn(), warn: vi.fn() },
}));

const mockPut = apiService.put as ReturnType<typeof vi.fn>;
const mockCreate = labTestComponentApi.createBulkForLabResult as ReturnType<
  typeof vi.fn
>;

const openPreviewWith = async (text: string) => {
  render(<TestComponentBulkEntry labResultId={7} orderedDate="2024-03-05" />);
  fireEvent.change(screen.getByPlaceholderText(/pastePlaceholder/), {
    target: { value: text },
  });
  fireEvent.click(screen.getByRole('tab', { name: /preview/i }));
  fireEvent.click(screen.getByText('labresults:completedDate.sameAsOrdered'));
  await screen.findByRole('table');
};

const savedRows = async () => {
  fireEvent.click(screen.getByRole('button', { name: /addComponents/ }));
  await waitFor(() => expect(mockCreate).toHaveBeenCalled());
  return mockCreate.mock.calls[0][1] as {
    test_name: string;
    status: string | null;
  }[];
};

const statusesFor = async (lines: string[]) => {
  // A first line with no keyword, so header detection is not involved
  await openPreviewWith(['Iron: 90 ug/dL (60-170)', ...lines].join('\n'));
  return (await savedRows()).slice(1).map(row => row.status);
};

describe('TestComponentBulkEntry statuses and header line', () => {
  beforeEach(() => {
    mockPut.mockReset().mockResolvedValue({});
    mockCreate
      .mockReset()
      .mockResolvedValue({ created_count: 1, components: [] });
  });

  test('ignores status words in test names and range labels', async () => {
    expect(
      await statusesFor([
        'Sodium: 160 mmol/L (Normal range: 135-145)',
        'Sodium 160 mmol/L Normal range: 135-145',
        'Low Density Lipoprotein: 90 mg/dL (0-99)',
        'High Sensitivity CRP: 2.1 mg/L (0-3)',
      ])
    ).toEqual(['high', null, 'normal', 'normal']);
  });

  test('reads the status column in each layout', async () => {
    expect(
      await statusesFor([
        'Glucose    95    mg/dL    70-100    High',
        'BUN,18,mg/dL,7-20,Low',
        'Calcium 9 mg/dL Abnormal',
        'Chloride: 100 mmol/L (96-106) Borderline',
        'Potassium: 4.0 mmol/L (3.5-5.1) (High)',
        'Albumin: 4.0 g/dL (3.5-5.0) [Normal]',
        'Magnesium: 2.0 mg/dL (1.7-2.2) Critical High',
        'Zinc    90    ug/dL    60-120    High    Final',
        'Glucose 125 High mg/dL 70-99',
        'Glucose 125 mg/dL High 70-99',
        'Glucose: 125 High mg/dL (70-99)',
        'HbA1c: 5.9 % (4.0-5.6) Low risk',
        'Copper: 100 ug/dL (70-140) (Critical High)',
      ])
    ).toEqual([
      'high',
      'low',
      'abnormal',
      'borderline',
      'high',
      'normal',
      'critical',
      'high',
      'high',
      'high',
      'high',
      'high',
      'critical',
    ]);
  });

  test('excludes the bound of a "<" or ">" range', async () => {
    expect(
      await statusesFor([
        'LDL: 120 mg/dL (<120)',
        'HDL: 40 mg/dL (>40)',
        'B12: 1200 pg/mL (<1,200)',
        'ApoB: 120 mg/dL (<=120)',
        'Folate: 40 ng/mL (≥40)',
      ])
    ).toEqual(['high', 'low', 'high', 'normal', 'normal']);
  });

  test('recalculates a derived status but keeps a reported one', async () => {
    await openPreviewWith(
      'Sodium: 160 mmol/L (Normal range: 135-145)\nBUN,18,mg/dL,7-20,Low'
    );
    fireEvent.change(screen.getByDisplayValue('160'), {
      target: { value: '140' },
    });
    fireEvent.change(screen.getByDisplayValue('18'), {
      target: { value: '10' },
    });

    expect((await savedRows()).map(row => row.status)).toEqual([
      'normal',
      'low',
    ]);
  });

  test('keeps a bound with a separator strict after a value edit', async () => {
    await openPreviewWith('B12: 900 pg/mL (<1,200)');
    fireEvent.change(screen.getByDisplayValue('900'), {
      target: { value: '1200' },
    });

    expect((await savedRows()).map(row => row.status)).toEqual(['high']);
  });

  test.each([
    'Testosterone: 500 ng/dL (300-1000)',
    'Testosterone 500',
    'HIV Test Result: Negative',
    'Glucose Test 95mg/dL',
    'Glucose Tolerance Test: 140 mg/dL (Reference range: 70-140)',
  ])('keeps a first line that is a result: %s', async line => {
    await openPreviewWith(`${line}\nIron: 90 ug/dL (60-170)`);
    expect(await savedRows()).toHaveLength(2);
  });

  test('reports a first line it cannot read instead of skipping it', async () => {
    const show = vi.spyOn(notifications, 'show');
    await openPreviewWith('HIV Test: Indeterminate\nIron: 90 ug/dL (60-170)');

    expect(show).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'Some Lines Could Not Be Parsed' })
    );
  });

  test.each([
    'Test Name          Value    Unit     Range       Status',
    'Test,Value,Unit,Reference Range,Status',
    'Lab Results 01/05/2024',
    'Lab Results 01.05.2024',
    'Test Name          Result 1    Unit    Range',
    'Test Name Result 1 Unit Range',
  ])('skips a header line: %s', async line => {
    await openPreviewWith(`${line}\nIron: 90 ug/dL (60-170)`);
    expect((await savedRows()).map(row => row.test_name)).toEqual(['Iron']);
  });
});
