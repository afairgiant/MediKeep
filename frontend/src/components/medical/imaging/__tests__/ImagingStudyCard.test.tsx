import { vi, describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import '@testing-library/jest-dom';
import ImagingStudyCard from '../ImagingStudyCard';
import { makeStudy } from './fixtures';

vi.mock('../../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatLongDate: (date: string) => `long:${date}`,
  }),
}));
vi.mock('../../../../services/logger', () => ({
  default: { error: vi.fn(), info: vi.fn(), warn: vi.fn() },
}));

const renderCard = (overrides = {}, handlers = {}) => {
  const props = {
    study: makeStudy(overrides),
    onView: vi.fn(),
    onEdit: vi.fn(),
    onDelete: vi.fn(),
    ...handlers,
  };
  render(
    <MantineProvider>
      <MemoryRouter>
        <Routes>
          <Route path="/" element={<ImagingStudyCard {...props} />} />
          <Route path="/imaging-studies/:id/viewer" element={<p>viewer</p>} />
        </Routes>
      </MemoryRouter>
    </MantineProvider>
  );
  return props;
};

describe('ImagingStudyCard', () => {
  it('shows the description, date, modalities and counts', () => {
    renderCard();

    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
    expect(screen.getByText('long:2026-03-04')).toBeInTheDocument();
    expect(screen.getByText('CT')).toBeInTheDocument();
    expect(screen.getByText('SR')).toBeInTheDocument();
    expect(screen.getByText('City Hospital')).toBeInTheDocument();
    expect(screen.getByText('120')).toBeInTheDocument();
    expect(screen.getByText('2 KB')).toBeInTheDocument();
  });

  it('falls back to modality names, and to "Not specified" for a missing date', () => {
    renderCard({ study_description: null, study_date: null });

    expect(screen.getByText('CT, SR')).toBeInTheDocument();
    expect(screen.getByText('Not specified')).toBeInTheDocument();
  });

  it('opens the study in the viewer without opening its details', async () => {
    const props = renderCard();

    await userEvent.click(screen.getByRole('link', { name: 'Open Viewer' }));

    expect(screen.getByText('viewer')).toBeInTheDocument();
    expect(props.onView).not.toHaveBeenCalled();
  });

  it('passes the study to edit and its id to delete', async () => {
    const props = renderCard();

    await userEvent.click(screen.getByRole('button', { name: /edit/i }));
    await userEvent.click(screen.getByRole('button', { name: /delete/i }));

    expect(props.onEdit).toHaveBeenCalledWith(props.study);
    expect(props.onDelete).toHaveBeenCalledWith(4);
  });
});
