import { vi } from 'vitest';
import render, {
  screen,
  fireEvent,
  waitFor,
} from '../../../../test-utils/render';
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

const RESULT_TEXT = 'labresults:textualResult.label';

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

const resultText = () => screen.getByRole('textbox', { name: RESULT_TEXT });

const editField = (value: string, next: string) => {
  const input = screen.getByDisplayValue(value);
  fireEvent.change(input, { target: { value: next } });
  fireEvent.blur(input);
};

const submit = () =>
  fireEvent.click(screen.getByRole('button', { name: /addComponents/ }));

describe('TestComponentBulkEntry values in the preview', () => {
  beforeEach(() => {
    mockPut.mockReset().mockResolvedValue({});
    mockCreate
      .mockReset()
      .mockResolvedValue({ created_count: 1, components: [] });
  });

  test('shows the result text and saves a correction to it', async () => {
    await openPreviewWith('CRP: <0.15 mg/dl (0-5)');
    const input = resultText();
    expect(input).toHaveValue('<0.15 mg/dl (0-5)');
    const rangeCell = input.closest('tr')!.querySelectorAll('td')[3];
    expect(rangeCell.querySelector('input')).toBeNull();

    fireEvent.change(input, { target: { value: '<0.10 mg/dl (0-5)' } });
    fireEvent.blur(input);
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({
        result_type: 'textual',
        textual_value: '<0.10 mg/dl (0-5)',
        value: null,
        unit: null,
      }),
    ]);
  });

  test('leaves out a row whose text was blanked', async () => {
    await openPreviewWith('Ketones: Trace\nGlucose: 95 mg/dL (70-100)');
    const input = resultText();

    fireEvent.change(input, { target: { value: '   ' } });
    fireEvent.blur(input);
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({ test_name: 'Glucose', value: 95 }),
    ]);
  });

  test('leaves out a row whose number was cleared', async () => {
    await openPreviewWith('Ketones: Trace\nGlucose: 95 mg/dL (70-100)');

    fireEvent.change(screen.getByDisplayValue('95'), {
      target: { value: '' },
    });
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({ test_name: 'Ketones' }),
    ]);
  });

  test('shows and saves a zero result', async () => {
    await openPreviewWith('Ketones: Trace\nBlasts: 0 % (<2)');

    expect(screen.getByDisplayValue('0')).toBeInTheDocument();
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toContainEqual(
      expect.objectContaining({ test_name: 'Blasts', value: 0 })
    );
  });

  test('shows a text range and keeps the bounds in step with an edit', async () => {
    await openPreviewWith(
      'Vitamin X: 12 ng/mL (Not Estab.)\nLDL: 90 mg/dL (<100)'
    );
    expect(screen.getByDisplayValue('Not Estab.')).toBeInTheDocument();

    editField('<100', '<130');
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({ ref_range_text: 'Not Estab.' }),
      expect.objectContaining({
        ref_range_text: '<130',
        ref_range_min: null,
        ref_range_max: 130,
      }),
    ]);
  });

  test('sends no bounds for an edited range that cannot be read safely', async () => {
    await openPreviewWith('LDL: 90 mg/dL (<100)\nHDL: 45 mg/dL (>40)');

    editField('<100', '100-70');
    editField('>40', '>1,500');
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({ ref_range_min: null, ref_range_max: null }),
      expect.objectContaining({ ref_range_min: null, ref_range_max: null }),
    ]);
  });

  test('sends no bound for a range number that was cleared', async () => {
    await openPreviewWith('Glucose: 95 mg/dL (70-100)');

    editField('70', '');
    submit();

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(mockCreate.mock.calls[0][1]).toEqual([
      expect.objectContaining({ ref_range_min: null, ref_range_max: 100 }),
    ]);
  });
});
