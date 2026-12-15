import { vi, describe, it, expect, beforeEach } from 'vitest';

import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { MantineProvider } from '@mantine/core';

vi.mock('../../../components/admin/AdminLayout', () => ({
  default: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));

vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({
    formatDateTime: (d: string) => d || '-',
    formatViewerDateTime: (d: string) => d || '-',
    formatDate: (d: string) => d || '-',
  }),
}));

vi.mock('@mantine/dates', () => ({
  DatePickerInput: ({ placeholder }: { placeholder?: string }) => (
    <input placeholder={placeholder} onChange={() => {}} />
  ),
}));

const notificationsShow = vi.hoisted(() => vi.fn());
vi.mock('@mantine/notifications', () => ({
  notifications: { show: notificationsShow },
}));

const api = vi.hoisted(() => ({
  listTrashContents: vi.fn(),
  restoreFromTrash: vi.fn(),
  permanentlyDeleteFromTrash: vi.fn(),
  cleanupTrash: vi.fn(),
}));
vi.mock('../../../services/api/adminApi', () => ({
  adminApiService: api,
  default: api,
}));

import TrashManagement from '../TrashManagement';

const attachment = {
  filename: 'report.pdf',
  trash_path: '/trash/2026-12-10/report.pdf',
  original_path: '/uploads/files/lab_results/report.pdf',
  deleted_at: '2026-12-10T10:00:00',
  reason: 'Deleted via API',
  size_bytes: 10,
  entity_type: 'lab-result',
};

const looseFile = {
  ...attachment,
  filename: 'photo.jpg',
  trash_path: '/trash/2026-12-10/photo.jpg',
  entity_type: null,
};

function renderPage() {
  return render(
    <MemoryRouter>
      <MantineProvider>
        <TrashManagement />
      </MantineProvider>
    </MemoryRouter>
  );
}

async function openRestore(filename: string) {
  renderPage();
  fireEvent.click(await screen.findByLabelText(`Restore ${filename}`));
}

describe('TrashManagement deletion time', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows a dash, not the word Unknown, when the deletion time is not known', async () => {
    api.listTrashContents.mockResolvedValue([
      attachment,
      { ...looseFile, deleted_at: 'Unknown' },
    ]);
    renderPage();

    expect(await screen.findByText(attachment.deleted_at)).toBeInTheDocument();
    expect(screen.queryByText('Unknown')).not.toBeInTheDocument();
  });
});

describe('TrashManagement restore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.listTrashContents.mockResolvedValue([attachment, looseFile]);
  });

  it('says a file deleted from a record is attached to it again', async () => {
    await openRestore('report.pdf');

    expect(
      await screen.findByText(
        'Restore report.pdf and attach it again to the record it was deleted from?'
      )
    ).toBeInTheDocument();
    expect(
      await screen.findByText(`Restores to: ${attachment.original_path}`)
    ).toBeInTheDocument();
  });

  it('says a file without a saved record is restored on its own', async () => {
    await openRestore('photo.jpg');

    expect(
      await screen.findByText(
        'Restore photo.jpg? It will not be attached to any record.'
      )
    ).toBeInTheDocument();
  });

  it('does not open a restore for a file whose record was deleted', async () => {
    api.listTrashContents.mockResolvedValue([
      { ...attachment, record_deleted: true },
    ]);
    renderPage();

    const button = await screen.findByLabelText('Restore report.pdf');
    expect(button).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(button);

    await expect(
      screen.findByText(/attach it again to the record/, {}, { timeout: 500 })
    ).rejects.toThrow();
    expect(api.restoreFromTrash).not.toHaveBeenCalled();
  });

  it('hides the destination when the original path is unknown', async () => {
    api.listTrashContents.mockResolvedValue([
      { ...looseFile, original_path: 'Unknown' },
    ]);
    await openRestore('photo.jpg');

    await screen.findByText(
      'Restore photo.jpg? It will not be attached to any record.'
    );
    expect(screen.queryByText(/Restores to:/)).not.toBeInTheDocument();
  });

  it.each([
    [1, 'report.pdf was restored and attached to its record again'],
    [0, 'report.pdf was restored but is not attached to any record'],
  ])('reports %i reattached rows in the toast', async (reattached, message) => {
    api.restoreFromTrash.mockResolvedValue({ status: 'success', reattached });
    await openRestore('report.pdf');

    fireEvent.click(await screen.findByRole('button', { name: /^Restore$/ }));

    await waitFor(() =>
      expect(notificationsShow).toHaveBeenCalledWith(
        expect.objectContaining({ message, color: 'green' })
      )
    );
    expect(api.restoreFromTrash).toHaveBeenCalledWith(attachment.trash_path);
  });

  it('shows the server reason when the record is gone', async () => {
    const reason =
      'The record this file was attached to has been deleted, so the file cannot be reattached.';
    api.restoreFromTrash.mockRejectedValue(new Error(reason));
    await openRestore('report.pdf');

    fireEvent.click(await screen.findByRole('button', { name: /^Restore$/ }));

    await waitFor(() =>
      expect(notificationsShow).toHaveBeenCalledWith(
        expect.objectContaining({ message: reason, color: 'red' })
      )
    );
  });
});
