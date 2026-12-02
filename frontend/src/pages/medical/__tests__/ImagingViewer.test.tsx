import {
  act,
  render,
  screen,
  waitFor,
  fireEvent,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { useEffect } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { makeStudy } from '../../../components/medical/imaging/__tests__/fixtures';
import type { ImagingSeries } from '../../../types/imaging';

const {
  getImagingStudy,
  getImagingStudySeries,
  releaseImageMemory,
  viewportProps,
  viewportMounts,
} = vi.hoisted(() => ({
  getImagingStudy: vi.fn(),
  getImagingStudySeries: vi.fn(),
  releaseImageMemory: vi.fn(),
  viewportProps: { current: null as null | Record<string, any> },
  viewportMounts: { count: 0 },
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
  releaseImageMemory,
}));
vi.mock('../../../components/medical/imaging/viewer/DicomViewport', () => ({
  default: function MockViewport(props: Record<string, any>) {
    useEffect(() => {
      viewportMounts.count += 1;
    }, []);
    viewportProps.current = props;
    return (
      <div data-testid="viewport" aria-label={props.label}>
        {props.imageIds.join(',')}|index:{props.index}|reset:{props.resetKey}
        |voi:
        {props.voiRange
          ? `${props.voiRange.lower},${props.voiRange.upper}`
          : 'file'}
      </div>
    );
  },
}));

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

  it('resets the view and the window together', async () => {
    renderPage();
    await ready();
    await userEvent.click(screen.getByText('Bone'));

    await userEvent.click(screen.getByRole('button', { name: 'Reset View' }));

    expect(viewport()).toHaveTextContent('reset:1');
    expect(viewport()).toHaveTextContent('voi:file');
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
