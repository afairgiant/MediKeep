import {
  act,
  render,
  screen,
  waitFor,
  fireEvent,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { forwardRef, useEffect, useImperativeHandle } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { makeStudy } from '../../../components/medical/imaging/__tests__/fixtures';
import type { ImagingSeries } from '../../../types/imaging';

const {
  getImagingStudy,
  getImagingStudySeries,
  releaseImageMemory,
  clearAllMeasurements,
  viewportProps,
  viewportMounts,
  handle,
  tagPanelProps,
} = vi.hoisted(() => ({
  getImagingStudy: vi.fn(),
  getImagingStudySeries: vi.fn(),
  releaseImageMemory: vi.fn(),
  clearAllMeasurements: vi.fn(),
  viewportProps: { current: null as null | Record<string, any> },
  viewportMounts: { count: 0 },
  tagPanelProps: { current: null as null | Record<string, any> },
  handle: {
    reset: vi.fn(),
    rotate: vi.fn(),
    flipHorizontal: vi.fn(),
    flipVertical: vi.fn(),
    clearMeasurements: vi.fn(),
    deleteSelectedMeasurements: vi.fn(),
  },
}));

vi.mock('../../../services/api', () => ({
  apiService: { getImagingStudy, getImagingStudySeries },
}));
vi.mock('../../../services/logger', () => ({ default: { error: vi.fn() } }));
vi.mock('../../../hooks/useDateFormat', () => ({
  useDateFormat: () => ({ formatLongDate: (value: string) => `long:${value}` }),
}));
vi.mock('../../../components', () => ({
  PageHeader: ({
    title,
    showBackButton = true,
  }: {
    title: string;
    showBackButton?: boolean;
  }) => (
    <div>
      {title}
      {showBackButton && <a href="/">header back</a>}
    </div>
  ),
}));
vi.mock('../../../components/medical/imaging/viewer/cornerstone', () => ({
  getSeriesImageIds: (_studyId: number, series: ImagingSeries) =>
    series.instances.map(instance => `img-${instance.id}`),
  getSeriesImageCount: (series: ImagingSeries) => `frames-${series.id}`,
  getSeriesInstanceAt: (series: ImagingSeries, index: number) =>
    series.instances[index] ?? null,
  getSeriesThumbnailImageId: (studyId: number, series: ImagingSeries) =>
    `thumb-${studyId}-${series.id}`,
  releaseImageMemory,
  clearAllMeasurements,
}));
vi.mock('../../../components/medical/imaging/viewer/DicomViewport', () => ({
  default: forwardRef(function MockViewport(props: Record<string, any>, ref) {
    useEffect(() => {
      viewportMounts.count += 1;
    }, []);
    useImperativeHandle(ref, () => handle);
    viewportProps.current = props;
    return (
      <div data-testid="viewport" aria-label={props.label}>
        {props.imageIds.join(',')}|index:{props.index}|voi:
        {props.voiRange
          ? `${props.voiRange.lower},${props.voiRange.upper}`
          : 'file'}
        |inverted:{String(props.inverted)}|playing:{String(props.playing)}
        |fps:{props.framesPerSecond}|pointer:{props.pointerTool}
      </div>
    );
  }),
}));

vi.mock('../../../components/medical/imaging/viewer/DicomTagPanel', () => ({
  default: function MockTagPanel(props: Record<string, any>) {
    tagPanelProps.current = props;
    return props.opened ? (
      <div data-testid="tag-panel">
        tags of {props.instanceId}
        <button type="button" onClick={props.onClose}>
          close tags
        </button>
      </div>
    ) : null;
  },
}));
vi.mock('../../../components/medical/imaging/viewer/SeriesThumbnail', () => ({
  default: ({ imageId }: { imageId: string | null }) => (
    <span data-testid="thumbnail">{imageId}</span>
  ),
}));

import { stubFullscreen } from '../../../test-utils/browserStubs';
import ImagingViewer from '../ImagingViewer';

const instances = (from: number, count: number) =>
  Array.from({ length: count }, (_, i) => ({
    id: from + i,
    sop_instance_uid: `1.${from + i}`,
    instance_number: i + 1,
    rows: 512,
    cols: 512,
    number_of_frames: null,
  }));

const axial: ImagingSeries = {
  id: 11,
  series_instance_uid: '2.1',
  modality: 'CT',
  series_number: 2,
  series_description: 'Axial 5mm',
  instance_count: 30,
  instances: instances(100, 30),
};
const scout: ImagingSeries = {
  id: 12,
  series_instance_uid: '2.2',
  modality: 'SR',
  series_number: 3,
  series_description: null,
  instance_count: 1,
  instances: instances(200, 1),
};

const renderPage = (path = '/imaging-studies/4/viewer') =>
  render(
    <MantineProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path="/imaging-studies/:studyId/viewer"
            element={<ImagingViewer />}
          />
        </Routes>
      </MemoryRouter>
    </MantineProvider>
  );

const viewport = () => screen.getByTestId('viewport');
const ready = () => screen.findByTestId('viewport');
const imageBox = () => viewport().parentElement!;
const showImage = async () => {
  await ready();
  act(() => viewportProps.current!.onImageShown(0));
};
const tool = (name: string) => screen.getByRole('button', { name });

describe('ImagingViewer page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    viewportMounts.count = 0;
    getImagingStudy.mockResolvedValue(makeStudy({ id: 4 }));
    getImagingStudySeries.mockResolvedValue([axial, scout]);
  });

  it('loads the study and opens the first series', async () => {
    renderPage();

    expect(screen.getByLabelText('Loading study...')).toBeInTheDocument();
    await ready();

    expect(getImagingStudy).toHaveBeenCalledWith(4, expect.anything());
    expect(screen.getByText('CT Chest with contrast')).toBeInTheDocument();
    expect(viewport()).toHaveTextContent('img-100');
    expect(screen.getByText('Image 1 of 30')).toBeInTheDocument();
  });

  it('offers a clear way back to the study in the list', async () => {
    renderPage();
    await ready();

    expect(
      screen.getByRole('link', { name: 'Back to Imaging Studies' })
    ).toHaveAttribute('href', '/imaging-studies?view=4');
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('counts frames, not files, in the series list', async () => {
    renderPage();
    await ready();

    expect(screen.getByText(/Images: frames-11/)).toBeInTheDocument();
  });

  it('says a link with a malformed study number was not found, without asking the server', async () => {
    renderPage('/imaging-studies/abc/viewer');

    expect(
      await screen.findByText(
        "This study couldn't be found, or you don't have access to it."
      )
    ).toBeInTheDocument();
    expect(getImagingStudy).not.toHaveBeenCalled();
  });

  it('says when the study is missing or not shared', async () => {
    getImagingStudy.mockRejectedValue({ status: 404 });
    renderPage();

    expect(
      await screen.findByText(
        "This study couldn't be found, or you don't have access to it."
      )
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Back to Imaging Studies' })
    ).toBeInTheDocument();
  });

  it('says when the study could not load for another reason', async () => {
    getImagingStudySeries.mockRejectedValue({ status: 500 });
    renderPage();

    expect(
      await screen.findByText("The study couldn't be loaded. Try again later.")
    ).toBeInTheDocument();
  });

  it('switches series from the list, starting it at its first image', async () => {
    renderPage();
    await ready();
    fireEvent.keyDown(viewport().parentElement!, { key: 'End' });

    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));

    expect(viewport()).toHaveTextContent('img-200|index:0');
    // A new viewport, so a late image from the previous series cannot draw
    expect(viewportMounts.count).toBe(2);
  });

  it('frees image memory only when the viewer closes', async () => {
    const { unmount } = renderPage();
    await ready();
    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));
    expect(releaseImageMemory).not.toHaveBeenCalled();

    unmount();

    expect(releaseImageMemory).toHaveBeenCalledTimes(1);
  });

  it('forgets the measurements only when the viewer closes', async () => {
    const { unmount } = renderPage();
    await ready();
    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));
    expect(clearAllMeasurements).not.toHaveBeenCalled();

    unmount();

    expect(clearAllMeasurements).toHaveBeenCalledTimes(1);
  });

  it('picks the pointer tool from the toolbar and the keyboard, and keeps it across series', async () => {
    renderPage();
    await showImage();
    expect(viewport()).toHaveTextContent('pointer:windowLevel');
    expect(
      screen.getByText(/Drag to adjust brightness and contrast/)
    ).toBeInTheDocument();

    await userEvent.click(tool('Measure length'));
    expect(viewport()).toHaveTextContent('pointer:length');
    expect(
      screen.getByText(/for an angle, click once more.*Right-drag to zoom/)
    ).toBeInTheDocument();

    fireEvent.keyDown(imageBox(), { key: 'a' });
    expect(viewport()).toHaveTextContent('pointer:angle');
    fireEvent.keyDown(imageBox(), { key: 'b' });
    expect(viewport()).toHaveTextContent('pointer:rectangle');

    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));
    expect(viewport()).toHaveTextContent('pointer:rectangle');

    act(() => viewportProps.current!.onImageShown(0));
    fireEvent.keyDown(imageBox(), { key: 'w' });
    expect(viewport()).toHaveTextContent('pointer:windowLevel');
  });

  it('opens the tag panel from the toolbar and the keyboard, following the shown image across series', async () => {
    renderPage();
    await showImage();
    expect(screen.queryByTestId('tag-panel')).not.toBeInTheDocument();
    expect(tool('DICOM tags')).toHaveAttribute('aria-pressed', 'false');

    await userEvent.click(tool('DICOM tags'));
    expect(screen.getByTestId('tag-panel')).toHaveTextContent('tags of 100');
    expect(tool('DICOM tags')).toHaveAttribute('aria-pressed', 'true');
    expect(tagPanelProps.current!.studyId).toBe(4);

    fireEvent.keyDown(imageBox(), { key: 'ArrowDown' });
    expect(screen.getByTestId('tag-panel')).toHaveTextContent('tags of 101');

    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));
    expect(screen.getByTestId('tag-panel')).toHaveTextContent('tags of 200');

    act(() => viewportProps.current!.onImageShown(0));
    fireEvent.keyDown(imageBox(), { key: 't' });
    expect(screen.queryByTestId('tag-panel')).not.toBeInTheDocument();

    fireEvent.keyDown(imageBox(), { key: 't' });
    await userEvent.click(screen.getByRole('button', { name: 'close tags' }));
    expect(screen.queryByTestId('tag-panel')).not.toBeInTheDocument();
  });

  it('shows a thumbnail of each series only where the series list is shown', async () => {
    const wide = vi.spyOn(window, 'matchMedia').mockImplementation(
      query =>
        ({
          matches: query === '(min-width: 62em)',
          media: query,
          addEventListener: vi.fn(),
          removeEventListener: vi.fn(),
          addListener: vi.fn(),
          removeListener: vi.fn(),
          onchange: null,
          dispatchEvent: vi.fn(),
        }) as MediaQueryList
    );
    try {
      renderPage();
      await ready();

      await waitFor(() =>
        expect(
          screen.getAllByTestId('thumbnail').map(item => item.textContent)
        ).toEqual(['thumb-4-11', 'thumb-4-12'])
      );
    } finally {
      wide.mockRestore();
    }
  });

  it('loads no thumbnails on narrow screens, where a menu picks the series', async () => {
    renderPage();
    await ready();

    expect(screen.queryByTestId('thumbnail')).not.toBeInTheDocument();
  });

  it('removes the selected measurement with Delete or Backspace, and clears them from the toolbar', async () => {
    renderPage();
    await showImage();

    fireEvent.keyDown(imageBox(), { key: 'Delete' });
    fireEvent.keyDown(imageBox(), { key: 'Backspace' });
    await userEvent.click(tool('Clear measurements'));

    expect(handle.deleteSelectedMeasurements).toHaveBeenCalledTimes(2);
    expect(handle.clearMeasurements).toHaveBeenCalledTimes(1);
    expect(imageBox().getAttribute('aria-keyshortcuts')!.split(' ')).toEqual(
      expect.arrayContaining(['Delete', 'Backspace'])
    );
  });

  it('leaves Delete and Backspace with Ctrl, Cmd or Alt to the browser', async () => {
    renderPage();
    await showImage();

    for (const modifier of ['ctrlKey', 'metaKey', 'altKey']) {
      fireEvent.keyDown(imageBox(), { key: 'Backspace', [modifier]: true });
    }

    expect(handle.deleteSelectedMeasurements).not.toHaveBeenCalled();
  });

  it('moves through images with the keyboard, staying in range', async () => {
    renderPage();
    await ready();
    const box = viewport().parentElement!;

    fireEvent.keyDown(box, { key: 'ArrowDown' });
    expect(screen.getByText('Image 2 of 30')).toBeInTheDocument();
    fireEvent.keyDown(box, { key: 'PageDown' });
    expect(screen.getByText('Image 12 of 30')).toBeInTheDocument();
    fireEvent.keyDown(box, { key: 'End' });
    fireEvent.keyDown(box, { key: 'ArrowRight' });
    expect(screen.getByText('Image 30 of 30')).toBeInTheDocument();
    fireEvent.keyDown(box, { key: 'Home' });
    fireEvent.keyDown(box, { key: 'ArrowUp' });
    expect(screen.getByText('Image 1 of 30')).toBeInTheDocument();
  });

  it('follows images the viewport moves to itself', async () => {
    renderPage();
    await ready();

    await waitFor(() => viewportProps.current!.onIndexChange(7));

    expect(screen.getByText('Image 8 of 30')).toBeInTheDocument();
  });

  it('offers CT window presets and passes the chosen window on', async () => {
    renderPage();
    await ready();

    await userEvent.click(screen.getByText('Lung'));

    expect(viewport()).toHaveTextContent('voi:-1350,150');
  });

  it('offers no CT presets for other modalities', async () => {
    getImagingStudySeries.mockResolvedValue([scout]);
    renderPage();
    await ready();

    expect(screen.queryByText('Lung')).not.toBeInTheDocument();
  });

  it('resets the view, the window and the invert together', async () => {
    renderPage();
    await showImage();
    await userEvent.click(screen.getByText('Bone'));
    await userEvent.click(tool('Invert'));

    await userEvent.click(tool('Reset View'));

    expect(handle.reset).toHaveBeenCalledTimes(1);
    expect(viewport()).toHaveTextContent('voi:file');
    expect(viewport()).toHaveTextContent('inverted:false');
  });

  it('keeps the image tools off until the first image is on screen', async () => {
    renderPage();
    await ready();

    expect(
      screen.getByRole('toolbar', { name: 'Image tools' })
    ).toBeInTheDocument();
    expect(tool('Rotate')).toBeDisabled();
    fireEvent.keyDown(imageBox(), { key: 'r' });
    expect(handle.rotate).not.toHaveBeenCalled();

    act(() => viewportProps.current!.onImageShown(0));

    expect(tool('Rotate')).toBeEnabled();
  });

  it('rotates and flips from the toolbar and the keyboard', async () => {
    renderPage();
    await showImage();

    await userEvent.click(tool('Rotate'));
    await userEvent.click(tool('Flip horizontally'));
    await userEvent.click(tool('Flip vertically'));
    fireEvent.keyDown(imageBox(), { key: 'R' });
    fireEvent.keyDown(imageBox(), { key: 'h' });
    fireEvent.keyDown(imageBox(), { key: 'v' });

    expect(handle.rotate).toHaveBeenCalledTimes(2);
    expect(handle.flipHorizontal).toHaveBeenCalledTimes(2);
    expect(handle.flipVertical).toHaveBeenCalledTimes(2);
  });

  it('finds the shortcut by key position on layouts without Latin letters', async () => {
    renderPage();
    await showImage();

    // The R key on a Russian layout
    fireEvent.keyDown(imageBox(), { key: 'к', code: 'KeyR' });
    // A Latin layout that puts its letters elsewhere goes by the letter
    fireEvent.keyDown(imageBox(), { key: 'o', code: 'KeyR' });
    fireEvent.keyDown(imageBox(), { key: 'h', code: 'KeyJ' });

    expect(handle.rotate).toHaveBeenCalledTimes(1);
    expect(handle.flipHorizontal).toHaveBeenCalledTimes(1);
  });

  it('leaves browser shortcuts such as Ctrl+R alone', async () => {
    renderPage();
    await showImage();

    fireEvent.keyDown(imageBox(), { key: 'r', ctrlKey: true });

    expect(handle.rotate).not.toHaveBeenCalled();
  });

  it('turns invert on and off, showing it as pressed', async () => {
    renderPage();
    await showImage();

    await userEvent.click(tool('Invert'));
    expect(tool('Invert')).toHaveAttribute('aria-pressed', 'true');
    expect(viewport()).toHaveTextContent('inverted:true');

    fireEvent.keyDown(imageBox(), { key: 'i' });
    expect(tool('Invert')).toHaveAttribute('aria-pressed', 'false');
    expect(viewport()).toHaveTextContent('inverted:false');
  });

  it('plays and pauses the series, at the chosen speed', async () => {
    renderPage();
    await showImage();

    await userEvent.click(tool('Play'));
    expect(viewport()).toHaveTextContent('playing:true');
    expect(viewport()).toHaveTextContent('fps:15');

    await userEvent.click(
      screen.getByRole('textbox', { name: 'Playback speed' })
    );
    await userEvent.click(
      await screen.findByRole('option', { name: '30 fps', hidden: true })
    );
    expect(viewport()).toHaveTextContent('fps:30');

    fireEvent.keyDown(imageBox(), { key: ' ' });
    expect(viewport()).toHaveTextContent('playing:false');
    expect(tool('Play')).toBeInTheDocument();
  });

  it('follows playback through the series', async () => {
    renderPage();
    await showImage();
    await userEvent.click(tool('Play'));

    act(() => viewportProps.current!.onIndexChange(4));

    expect(screen.getByText('Image 5 of 30')).toBeInTheDocument();
    expect(viewport()).toHaveTextContent('playing:true');
  });

  it('pauses when moving through images by hand', async () => {
    renderPage();
    await showImage();
    await userEvent.click(tool('Play'));

    fireEvent.keyDown(imageBox(), { key: 'ArrowDown' });

    expect(viewport()).toHaveTextContent('playing:false');
  });

  it('shows playback as paused when it stops on its own', async () => {
    renderPage();
    await showImage();
    await userEvent.click(tool('Play'));

    act(() => viewportProps.current!.onPlaybackStopped());

    expect(tool('Play')).toBeInTheDocument();
  });

  it('pauses when scrolling through images with the wheel', async () => {
    renderPage();
    await showImage();
    await userEvent.click(tool('Play'));

    fireEvent.wheel(viewport(), { deltaY: 100 });

    expect(viewport()).toHaveTextContent('playing:false');
  });

  it('toggles once for a held key, but keeps rotating', async () => {
    renderPage();
    await showImage();

    fireEvent.keyDown(imageBox(), { key: 'i' });
    fireEvent.keyDown(imageBox(), { key: 'i', repeat: true });
    fireEvent.keyDown(imageBox(), { key: ' ' });
    fireEvent.keyDown(imageBox(), { key: ' ', repeat: true });
    fireEvent.keyDown(imageBox(), { key: 'r' });
    fireEvent.keyDown(imageBox(), { key: 'r', repeat: true });

    expect(viewport()).toHaveTextContent('inverted:true|playing:true');
    expect(handle.rotate).toHaveBeenCalledTimes(2);
  });

  it('offers no playback for a single image', async () => {
    getImagingStudySeries.mockResolvedValue([scout]);
    renderPage();
    await showImage();

    expect(
      screen.queryByRole('button', { name: 'Play' })
    ).not.toBeInTheDocument();
    fireEvent.keyDown(imageBox(), { key: ' ' });
    expect(viewport()).toHaveTextContent('playing:false');
  });

  it('announces only the shortcuts of tools on offer', async () => {
    getImagingStudySeries.mockResolvedValue([scout]);
    renderPage();
    await showImage();

    const shortcuts = imageBox().getAttribute('aria-keyshortcuts')!.split(' ');

    expect(shortcuts).toEqual(expect.arrayContaining(['ArrowDown', 'R', 'I']));
    expect(shortcuts).not.toContain('Space');
    expect(shortcuts).not.toContain('F');
  });

  it('starts a new series upright, positive and paused, with the tools waiting for its image', async () => {
    renderPage();
    await showImage();
    await userEvent.click(tool('Invert'));
    await userEvent.click(tool('Play'));

    await userEvent.click(screen.getByRole('button', { name: /Series 3/ }));

    expect(viewport()).toHaveTextContent('inverted:false|playing:false');
    expect(tool('Rotate')).toBeDisabled();
  });

  it('offers no fullscreen where the browser cannot do it', async () => {
    renderPage();
    await showImage();

    expect(
      screen.queryByRole('button', { name: 'Fullscreen' })
    ).not.toBeInTheDocument();
  });

  describe('fullscreen', () => {
    let fullscreen: ReturnType<typeof stubFullscreen>;

    beforeEach(() => {
      fullscreen = stubFullscreen();
    });

    afterEach(() => fullscreen.restore());

    it('shows the image, its tools and its slider fullscreen, and leaves again', async () => {
      renderPage();
      await showImage();

      await userEvent.click(tool('Fullscreen'));

      const shown = fullscreen.requestFullscreen.mock
        .contexts[0] as HTMLElement;
      expect(shown).toContainElement(viewport());
      expect(shown).toContainElement(screen.getByRole('toolbar'));
      expect(shown).toContainElement(screen.getByRole('slider'));
      expect(tool('Exit fullscreen')).toBeInTheDocument();
      await userEvent.click(tool('DICOM tags'));
      expect(shown).toContainElement(screen.getByTestId('tag-panel'));

      fireEvent.keyDown(imageBox(), { key: 'f' });
      expect(fullscreen.exitFullscreen).toHaveBeenCalled();
      expect(tool('Fullscreen')).toBeInTheDocument();
    });

    it('notices leaving fullscreen with Esc', async () => {
      renderPage();
      await showImage();
      await userEvent.click(tool('Fullscreen'));

      act(() => fullscreen.change(null));

      expect(tool('Fullscreen')).toBeInTheDocument();
    });
  });

  it('marks only the image that failed, and keeps the rest usable', async () => {
    renderPage();
    await ready();

    await waitFor(() => viewportProps.current!.onImageFailed(0));
    expect(
      screen.getByText("This image couldn't be displayed.")
    ).toBeInTheDocument();

    fireEvent.keyDown(viewport().parentElement!, { key: 'ArrowDown' });
    expect(
      screen.queryByText("This image couldn't be displayed.")
    ).not.toBeInTheDocument();
  });

  it('clears a failed mark once that image loads on a later visit', async () => {
    renderPage();
    await ready();
    await waitFor(() => viewportProps.current!.onImageFailed(0));
    expect(
      screen.getByText("This image couldn't be displayed.")
    ).toBeInTheDocument();

    act(() => viewportProps.current!.onImageShown(0));

    expect(
      screen.queryByText("This image couldn't be displayed.")
    ).not.toBeInTheDocument();
  });

  it('says so when the viewer cannot start in this browser', async () => {
    renderPage();
    await ready();

    await waitFor(() => viewportProps.current!.onUnavailable());

    expect(
      screen.getByText("The viewer couldn't start in this browser.")
    ).toBeInTheDocument();
  });
});
