import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import type {
  DicomTag,
  ImagingInstanceTags,
} from '../../../../../types/imaging';

const { getImagingInstanceTags, loggerError } = vi.hoisted(() => ({
  getImagingInstanceTags: vi.fn(),
  loggerError: vi.fn(),
}));

vi.mock('../../../../../services/api', () => ({
  apiService: { getImagingInstanceTags },
}));
vi.mock('../../../../../services/logger', () => ({
  default: { error: loggerError },
}));

import DicomTagPanel from '../DicomTagPanel';

type Settle = {
  resolve: (_value: ImagingInstanceTags) => void;
  reject: (_error: Error) => void;
};

const tag = (overrides: Partial<DicomTag>): DicomTag => ({
  tag: '0008,0060',
  keyword: 'Modality',
  name: 'Modality',
  vr: 'CS',
  value: 'CT',
  binary_length: null,
  items: null,
  ...overrides,
});

const response = (
  tags: DicomTag[],
  truncated = false
): ImagingInstanceTags => ({ tags, truncated });

const renderPanel = (
  props: Partial<Parameters<typeof DicomTagPanel>[0]> = {}
) => {
  const allProps = {
    studyId: 7,
    instanceId: 1,
    opened: true,
    onClose: vi.fn(),
    ...props,
  };
  const view = render(
    <MantineProvider>
      <DicomTagPanel {...allProps} />
    </MantineProvider>
  );
  const rerender = (next: Partial<typeof allProps>) =>
    view.rerender(
      <MantineProvider>
        <DicomTagPanel {...allProps} {...next} />
      </MantineProvider>
    );
  return { ...allProps, rerender };
};

describe('DicomTagPanel', () => {
  beforeEach(() => {
    getImagingInstanceTags.mockReset();
    loggerError.mockReset();
  });

  it('lists the shown image’s tags, naming private and binary ones', async () => {
    getImagingInstanceTags.mockResolvedValue(
      response([
        tag({}),
        tag({
          tag: '0009,1010',
          keyword: '',
          name: '',
          vr: 'OB',
          value: null,
          binary_length: 2048,
        }),
        tag({
          tag: '0008,2218',
          keyword: 'AnatomicRegionSequence',
          name: 'Anatomic Region Sequence',
          vr: 'SQ',
          value: null,
          items: [
            [tag({ tag: '0008,0104', name: 'Code Meaning', value: 'Chest' })],
          ],
        }),
      ])
    );

    renderPanel();

    expect(await screen.findByText('CT')).toBeInTheDocument();
    expect(getImagingInstanceTags).toHaveBeenCalledWith(
      7,
      1,
      expect.any(AbortSignal)
    );
    expect(screen.getByText('Private tag')).toBeInTheDocument();
    expect(screen.getByText('Binary data, 2 KB')).toBeInTheDocument();
    expect(screen.getByText('Items: 1')).toBeInTheDocument();
    expect(screen.getByText('Item 1')).toBeInTheDocument();
    expect(screen.getByText('Chest')).toBeInTheDocument();
  });

  it('filters by search text', async () => {
    getImagingInstanceTags.mockResolvedValue(
      response([
        tag({}),
        tag({
          tag: '0010,0010',
          keyword: 'PatientName',
          name: "Patient's Name",
          vr: 'PN',
          value: 'Doe^Jane',
        }),
      ])
    );
    renderPanel();
    await screen.findByText('CT');

    await userEvent.type(
      screen.getByRole('textbox', { name: 'Search tags' }),
      'jane'
    );

    await waitFor(() =>
      expect(screen.queryByText('CT')).not.toBeInTheDocument()
    );
    expect(screen.getByText('Doe^Jane')).toBeInTheDocument();

    await userEvent.clear(screen.getByRole('textbox', { name: 'Search tags' }));
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Search tags' }),
      'zzz'
    );
    expect(
      await screen.findByText('No tags match your search.')
    ).toBeInTheDocument();
  });

  it('fetches only the image settled on while scrolling, and each image once', async () => {
    getImagingInstanceTags.mockImplementation((_study, instanceId) =>
      Promise.resolve(response([tag({ value: `image ${instanceId}` })]))
    );
    const { rerender } = renderPanel({ instanceId: 1 });
    rerender({ instanceId: 2 });
    rerender({ instanceId: 3 });

    expect(await screen.findByText('image 3')).toBeInTheDocument();
    expect(getImagingInstanceTags.mock.calls.map(call => call[1])).toEqual([3]);

    rerender({ instanceId: 4 });
    expect(await screen.findByText('image 4')).toBeInTheDocument();
    rerender({ instanceId: 3 });
    expect(await screen.findByText('image 3')).toBeInTheDocument();
    expect(getImagingInstanceTags.mock.calls.map(call => call[1])).toEqual([
      3, 4,
    ]);
  });

  it('drops the last image’s tags for a series with no images', async () => {
    getImagingInstanceTags.mockResolvedValue(response([tag({})]));
    const { rerender } = renderPanel({ instanceId: 1 });
    await screen.findByText('CT');

    rerender({ instanceId: null });

    expect(screen.queryByText('CT')).not.toBeInTheDocument();
    expect(screen.getByText('This series has no images.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Loading tags...')).not.toBeInTheDocument();
  });

  it('keeps only the most recently shown images’ tags', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      getImagingInstanceTags.mockImplementation((_study, instanceId) =>
        Promise.resolve(response([tag({ value: `image ${instanceId}` })]))
      );
      const { rerender } = renderPanel({ instanceId: 1 });
      const show = async (instanceId: number) => {
        rerender({ instanceId });
        await act(() => vi.advanceTimersByTimeAsync(300));
        expect(screen.getByText(`image ${instanceId}`)).toBeInTheDocument();
      };
      await act(() => vi.advanceTimersByTimeAsync(300));
      // Image 2 stays cached by being shown again before it would be the oldest
      for (let id = 2; id <= 20; id += 1) await show(id);
      await show(2);
      await show(21);
      await show(22);
      getImagingInstanceTags.mockClear();

      await show(2);
      expect(getImagingInstanceTags).not.toHaveBeenCalled();
      await show(1);
      expect(getImagingInstanceTags.mock.calls.map(call => call[1])).toEqual([
        1,
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('cancels a request for an image the viewer has moved past', async () => {
    const signals: AbortSignal[] = [];
    getImagingInstanceTags.mockImplementation(
      (_study, _instance, signal: AbortSignal) => {
        signals.push(signal);
        return new Promise(() => {});
      }
    );
    const { rerender } = renderPanel({ instanceId: 1 });
    await waitFor(() => expect(signals).toHaveLength(1));

    rerender({ instanceId: 2 });

    expect(signals[0].aborted).toBe(true);
  });

  it.each([
    [
      'answers',
      (settle: Settle) => settle.resolve(response([tag({ value: 'image 2' })])),
    ],
    ['fails', (settle: Settle) => settle.reject(new Error('late'))],
  ])(
    'keeps the shown image’s tags when a cancelled request still %s',
    async (_outcome, finish) => {
      let late: Settle | undefined;
      getImagingInstanceTags.mockImplementation((_study, instanceId) =>
        instanceId === 1
          ? Promise.resolve(response([tag({ value: 'image 1' })]))
          : new Promise((resolve, reject) => {
              late = { resolve, reject };
            })
      );
      const { rerender } = renderPanel({ instanceId: 1 });
      await screen.findByText('image 1');
      rerender({ instanceId: 2 });
      await waitFor(() => expect(late).toBeDefined());

      rerender({ instanceId: 1 });
      await act(async () => finish(late!));

      expect(screen.getByText('image 1')).toBeInTheDocument();
      expect(screen.queryByText('image 2')).not.toBeInTheDocument();
      expect(
        screen.queryByText("The tags couldn't be loaded.")
      ).not.toBeInTheDocument();
      expect(
        screen.queryByLabelText('Loading tags...')
      ).not.toBeInTheDocument();
    }
  );

  it('fetches nothing while closed', async () => {
    renderPanel({ opened: false });

    await new Promise(resolve => setTimeout(resolve, 400));
    expect(getImagingInstanceTags).not.toHaveBeenCalled();
  });

  it('says so when the tags cannot be loaded, without logging the image', async () => {
    getImagingInstanceTags.mockRejectedValue(new Error('boom'));

    renderPanel();

    expect(
      await screen.findByText("The tags couldn't be loaded.")
    ).toBeInTheDocument();
    expect(loggerError).toHaveBeenCalledWith(
      'imaging_tags_load_failed',
      expect.not.objectContaining({ instanceId: expect.anything() })
    );
  });

  it('warns when the server left tags out', async () => {
    getImagingInstanceTags.mockResolvedValue(response([tag({})], true));

    renderPanel();

    expect(
      await screen.findByText(
        'This image has more tags or sequence items than can be shown, so some are left out.'
      )
    ).toBeInTheDocument();
  });

  it('renders in place rather than at the end of the page, so it shows in fullscreen', async () => {
    getImagingInstanceTags.mockResolvedValue(response([tag({})]));
    const { container } = render(
      <MantineProvider>
        <DicomTagPanel studyId={7} instanceId={1} opened onClose={vi.fn()} />
      </MantineProvider>
    );

    expect(container).toContainElement(await screen.findByRole('dialog'));
  });

  it('closes from its close button', async () => {
    getImagingInstanceTags.mockResolvedValue(response([tag({})]));
    const { onClose } = renderPanel();
    await screen.findByText('CT');

    await userEvent.click(
      screen.getByRole('dialog').querySelector('button.mantine-Drawer-close')!
    );

    expect(onClose).toHaveBeenCalled();
  });
});
