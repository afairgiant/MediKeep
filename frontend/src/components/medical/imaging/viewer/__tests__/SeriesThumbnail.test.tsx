import { act, render, screen, waitFor } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

type ObserverCallback = ConstructorParameters<typeof IntersectionObserver>[0];

const { renderThumbnail, drawImage, observers } = vi.hoisted(() => ({
  renderThumbnail: vi.fn(),
  drawImage: vi.fn(),
  observers: [] as {
    callback: ObserverCallback;
    disconnect: ReturnType<typeof vi.fn>;
  }[],
}));

vi.mock('../cornerstone', () => ({ renderThumbnail }));

import SeriesThumbnail from '../SeriesThumbnail';

const renderThumbnailFor = (imageId: string | null) =>
  render(
    <MantineProvider>
      <SeriesThumbnail imageId={imageId} size={56} />
    </MantineProvider>
  );

const scrollIntoView = () =>
  act(() =>
    observers.forEach(({ callback }) =>
      callback(
        [{ isIntersecting: true } as IntersectionObserverEntry],
        {} as IntersectionObserver
      )
    )
  );

describe('SeriesThumbnail', () => {
  const realObserver = globalThis.IntersectionObserver;

  beforeEach(() => {
    renderThumbnail.mockReset();
    drawImage.mockReset();
    observers.length = 0;
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      drawImage,
    } as unknown as CanvasRenderingContext2D);
    globalThis.IntersectionObserver = vi.fn(function (
      callback: ObserverCallback
    ) {
      const observer = { callback, disconnect: vi.fn() };
      observers.push(observer);
      return { observe: vi.fn(), disconnect: observer.disconnect };
    }) as unknown as typeof IntersectionObserver;
  });

  afterEach(() => {
    globalThis.IntersectionObserver = realObserver;
  });

  it('loads nothing until scrolled into view', async () => {
    renderThumbnailFor('wadouri:/a');

    await Promise.resolve();
    expect(renderThumbnail).not.toHaveBeenCalled();
  });

  it('copies the shared render onto its own canvas once in view', async () => {
    const source = document.createElement('canvas');
    renderThumbnail.mockResolvedValue(source);
    renderThumbnailFor('wadouri:/a');

    scrollIntoView();

    await waitFor(() =>
      expect(screen.getByTestId('series-thumbnail')).toBeVisible()
    );
    expect(renderThumbnail).toHaveBeenCalledWith('wadouri:/a');
    expect(drawImage).toHaveBeenCalledWith(source, 0, 0, 56, 56);
    expect(observers[0].disconnect).toHaveBeenCalled();
  });

  it('keeps the canvas hidden when the image cannot be drawn', async () => {
    renderThumbnail.mockRejectedValue(new Error('decode failed'));
    renderThumbnailFor('wadouri:/a');

    scrollIntoView();

    await waitFor(() => expect(renderThumbnail).toHaveBeenCalled());
    await Promise.resolve();
    expect(drawImage).not.toHaveBeenCalled();
    expect(screen.getByTestId('series-thumbnail')).not.toBeVisible();
  });

  it('loads nothing for a series with no image worth loading', async () => {
    renderThumbnailFor(null);

    scrollIntoView();

    await Promise.resolve();
    expect(renderThumbnail).not.toHaveBeenCalled();
    expect(screen.getByTestId('series-thumbnail')).not.toBeVisible();
  });

  it('loads straight away where the browser cannot tell what is in view', async () => {
    globalThis.IntersectionObserver =
      undefined as unknown as typeof IntersectionObserver;
    renderThumbnail.mockResolvedValue(document.createElement('canvas'));

    renderThumbnailFor('wadouri:/a');

    await waitFor(() =>
      expect(renderThumbnail).toHaveBeenCalledWith('wadouri:/a')
    );
  });

  it('is hidden from assistive tech, since the series name labels it', () => {
    const { container } = renderThumbnailFor('wadouri:/a');

    expect(container.querySelector('[aria-hidden="true"]')).toContainElement(
      screen.getByTestId('series-thumbnail')
    );
  });
});
