import { describe, expect, test, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import FieldRenderer from '../FieldRenderer';

vi.mock('react-i18next', () => {
  const t = (key: string, fallback?: string) =>
    typeof fallback === 'string' ? fallback : key;
  return { useTranslation: () => ({ t }) };
});

const renderChoiceField = (choices: string[]) =>
  render(
    <FieldRenderer
      field={{
        name: 'donation_type',
        type: 'string',
        nullable: false,
        primary_key: false,
        choices,
      }}
      value=""
      modelName="blood_donation"
      onFieldChange={vi.fn()}
    />
  );

describe('FieldRenderer choice labels', () => {
  test('replaces every underscore and hyphen with a space', () => {
    renderChoiceField(['double_red_cells', 'life-threatening', 'in-progress']);

    expect(
      screen.getByRole('option', { name: 'Double red cells' })
    ).toHaveValue('double_red_cells');
    expect(
      screen.getByRole('option', { name: 'Life threatening' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('option', { name: 'In progress' })
    ).toBeInTheDocument();
  });
});

describe('FieldRenderer date-time input', () => {
  const field = {
    name: 'recorded_date',
    type: 'datetime',
    nullable: false,
    primary_key: false,
  };
  // Built from the clock of whoever runs the test, so it holds in any zone
  const localNoon = new Date(2026, 11, 15, 12, 0);

  const renderField = (value: string, onFieldChange = vi.fn()) => (
    <FieldRenderer
      field={field}
      value={value}
      modelName="vitals"
      saving={false}
      onFieldChange={onFieldChange}
    />
  );

  test('shows an instant on the viewer clock', () => {
    render(renderField(localNoon.toISOString()));

    expect(screen.getByDisplayValue('2026-12-15T12:00')).toBeInTheDocument();
  });

  test('hands back an instant in UTC, and shows the same time again', () => {
    const onFieldChange = vi.fn();
    const { rerender } = render(
      renderField(localNoon.toISOString(), onFieldChange)
    );

    fireEvent.change(screen.getByDisplayValue('2026-12-15T12:00'), {
      target: { value: '2026-12-15T12:30' },
    });
    const sent = onFieldChange.mock.calls[0][1];
    expect(sent).toBe(new Date(2026, 11, 15, 12, 30).toISOString());

    rerender(renderField(sent, onFieldChange));
    expect(screen.getByDisplayValue('2026-12-15T12:30')).toBeInTheDocument();
  });

  test('reads a time with no zone as UTC, as the server stores it', () => {
    render(renderField('2026-12-15T17:00:00'));

    expect(
      screen.getByDisplayValue(
        (() => {
          const d = new Date('2026-12-15T17:00:00Z');
          const pad = (n: number) => String(n).padStart(2, '0');
          return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
        })()
      )
    ).toBeInTheDocument();
  });

  test('leaves a date-only column as a date', () => {
    render(
      <FieldRenderer
        field={{ ...field, name: 'birth_date', type: 'date' }}
        value="2026-12-15"
        modelName="patient"
        saving={false}
        onFieldChange={vi.fn()}
      />
    );

    expect(screen.getByDisplayValue('2026-12-15')).toHaveAttribute(
      'type',
      'date'
    );
  });
});
