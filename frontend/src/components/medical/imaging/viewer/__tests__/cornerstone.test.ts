import { describe, it, expect, vi, beforeEach } from 'vitest';

const {
  initCore,
  initLoader,
  initTools,
  addTool,
  removeAllAnnotations,
  setMaxCacheSize,
  handleUnauthorized,
  purgeCache,
  clearMetadata,
  clearQuery,
  cachedImages,
  pendingImages,
  imageEvents,
  loadImageToCanvas,
  getShouldUseCPURendering,
} = vi.hoisted(() => ({
  initCore: vi.fn(),
  initLoader: vi.fn(),
  initTools: vi.fn(),
  addTool: vi.fn(),
  removeAllAnnotations: vi.fn(),
  setMaxCacheSize: vi.fn(),
  handleUnauthorized: vi.fn(),
  purgeCache: vi.fn(),
  clearMetadata: vi.fn(),
  clearQuery: vi.fn(),
  cachedImages: new Set<string>(),
  pendingImages: new Set<string>(),
  imageEvents: new EventTarget(),
  loadImageToCanvas: vi.fn(),
  getShouldUseCPURendering: vi.fn(() => false),
}));

vi.mock('@cornerstonejs/core', () => ({
  init: initCore,
  Enums: {
    Events: {
      IMAGE_CACHE_IMAGE_ADDED: 'added',
      IMAGE_CACHE_IMAGE_REMOVED: 'removed',
      IMAGE_LOADED: 'loaded',
      IMAGE_LOAD_FAILED: 'failed',
    },
  },
  eventTarget: imageEvents,
  getShouldUseCPURendering,
  utilities: { loadImageToCanvas },
  cache: {
    setMaxCacheSize,
    purgeCache,
    getMaxCacheSize: () => 1024 * 1024 * 1024,
    getImageLoadObject: (imageId: string) =>
      cachedImages.has(imageId) || pendingImages.has(imageId) ? {} : undefined,
    isLoaded: (imageId: string) => cachedImages.has(imageId),
    removeImageLoadObject: (imageId: string) => {
      cachedImages.delete(imageId);
      imageEvents.dispatchEvent(
        new CustomEvent('removed', { detail: { imageId } })
      );
    },
  },
}));
vi.mock('@cornerstonejs/dicom-image-loader', () => ({ init: initLoader }));
vi.mock('@cornerstonejs/metadata', () => ({
  Enums: { MetadataModules: { NATURALIZED: 'naturalized' } },
  metaData: { clear: clearMetadata, clearQuery },
}));
vi.mock('@cornerstonejs/tools', () => ({
  init: initTools,
  addTool,
  annotation: { state: { removeAllAnnotations } },
  AngleTool: { toolName: 'Angle' },
  LengthTool: { toolName: 'Length' },
  RectangleROITool: { toolName: 'RectangleROI' },
  PanTool: { toolName: 'Pan' },
  StackScrollTool: { toolName: 'StackScroll' },
  WindowLevelTool: { toolName: 'WindowLevel' },
  ZoomTool: { toolName: 'Zoom' },
}));
vi.mock('../../../../../services/api', () => ({
  apiService: {
    getImagingInstanceFileUrl: (studyId: number, instanceId: number) =>
      `/api/v1/imaging-studies/${studyId}/instances/${instanceId}/file`,
  },
}));
vi.mock('../../../../../utils/loginRedirect', () => ({ handleUnauthorized }));

const instance = (id: number, frames: number | null = null) => ({
  id,
  sop_instance_uid: `1.${id}`,
  instance_number: id,
  rows: 512,
  cols: 512,
  number_of_frames: frames,
});

const setPointer = (coarse: boolean) =>
  vi.spyOn(window, 'matchMedia').mockImplementation(
    query =>
      ({
        matches: coarse && query === '(pointer: coarse)',
      }) as MediaQueryList
  );

describe('getSeriesImageIds', () => {
  it('gives one wadouri ID per single-frame image, in stored order', async () => {
    const { getSeriesImageIds } = await import('../cornerstone');

    expect(
      getSeriesImageIds(3, { instances: [instance(8), instance(9, 1)] })
    ).toEqual([
      'wadouri:/api/v1/imaging-studies/3/instances/8/file',
      'wadouri:/api/v1/imaging-studies/3/instances/9/file',
    ]);
  });

  it('expands a multi-frame image into frames numbered from 1', async () => {
    const { getSeriesImageIds } = await import('../cornerstone');

    expect(getSeriesImageIds(3, { instances: [instance(5, 3)] })).toEqual([
      'wadouri:/api/v1/imaging-studies/3/instances/5/file?frame=1',
      'wadouri:/api/v1/imaging-studies/3/instances/5/file?frame=2',
      'wadouri:/api/v1/imaging-studies/3/instances/5/file?frame=3',
    ]);
  });
});

describe('getSeriesImageCount', () => {
  it('counts every frame, and an image with no frame count as one', async () => {
    const { getSeriesImageCount } = await import('../cornerstone');

    expect(
      getSeriesImageCount({
        instances: [instance(1), instance(2, 120), instance(3, 0)],
      })
    ).toBe(122);
  });
});

describe('getSeriesInstanceAt', () => {
  it('finds the instance holding an image, counting frames', async () => {
    const { getSeriesInstanceAt } = await import('../cornerstone');
    const series = { instances: [instance(1), instance(2, 3), instance(3)] };

    expect(
      [0, 1, 3, 4, 5].map(index => getSeriesInstanceAt(series, index)?.id)
    ).toEqual([1, 2, 2, 3, undefined]);
  });
});

describe('releaseImageMemory', () => {
  it('frees decoded images and the file bytes the loader keeps as metadata', async () => {
    const { releaseImageMemory } = await import('../cornerstone');

    releaseImageMemory();

    expect(purgeCache).toHaveBeenCalled();
    expect(clearMetadata).toHaveBeenCalledWith('naturalized');
  });
});

const FILE = 'wadouri:/api/v1/imaging-studies/3/instances/5/file';

const cacheImage = (imageId: string) => {
  cachedImages.add(imageId);
  imageEvents.dispatchEvent(
    new CustomEvent('added', { detail: { image: { imageId } } })
  );
};

const evict = (imageId: string) => {
  cachedImages.delete(imageId);
  imageEvents.dispatchEvent(
    new CustomEvent('removed', { detail: { imageId } })
  );
};

const clearedFiles = () =>
  clearQuery.mock.calls
    .filter(([type]) => type === 'naturalized')
    .map(([, query]) => query);

describe('file bytes kept by the loader', () => {
  beforeEach(async () => {
    vi.resetModules();
    vi.clearAllMocks();
    vi.restoreAllMocks();
    cachedImages.clear();
    pendingImages.clear();
    setPointer(false);
    const { initCornerstone } = await import('../cornerstone');
    await initCornerstone();
  });

  it('are freed when the image from that file leaves the cache', () => {
    cacheImage(FILE);
    expect(clearQuery).not.toHaveBeenCalled();

    evict(FILE);

    expect(clearedFiles()).toContain(FILE);
  });

  it('are kept for a multi-frame file until its last cached frame goes', () => {
    cacheImage(`${FILE}?frame=1`);
    cacheImage(`${FILE}?frame=2`);

    evict(`${FILE}?frame=1`);
    expect(clearedFiles()).not.toContain(FILE);

    evict(`${FILE}?frame=2`);
    expect(clearedFiles()).toContain(FILE);
  });

  it('are freed with a released series, along with its decoded images', async () => {
    const { releaseSeriesImages } = await import('../cornerstone');
    cacheImage(FILE);

    releaseSeriesImages([FILE]);

    expect(cachedImages.has(FILE)).toBe(false);
    expect(clearedFiles()).toContain(FILE);
  });

  it('leave a released image still loading in the cache, to settle and be evicted as usual', async () => {
    const { releaseSeriesImages } = await import('../cornerstone');
    pendingImages.add(FILE);

    releaseSeriesImages([FILE]);

    expect(pendingImages.has(FILE)).toBe(true);
    expect(clearedFiles()).not.toContain(FILE);
  });

  it('are freed when a load finishes after its image was released', () => {
    const loaded = (imageId: string) =>
      imageEvents.dispatchEvent(
        new CustomEvent('loaded', { detail: { image: { imageId } } })
      );
    cachedImages.add(FILE);
    loaded(FILE);
    expect(clearedFiles()).not.toContain(FILE);

    cachedImages.delete(FILE);
    loaded(FILE);

    expect(clearedFiles()).toContain(FILE);
  });

  it('are freed when a load fails', () => {
    imageEvents.dispatchEvent(
      new CustomEvent('failed', { detail: { imageId: FILE } })
    );

    expect(clearedFiles()).toContain(FILE);
  });
});

describe('clearAllMeasurements', () => {
  it('removes every measurement', async () => {
    const { clearAllMeasurements } = await import('../cornerstone');

    clearAllMeasurements();

    expect(removeAllAnnotations).toHaveBeenCalledTimes(1);
  });
});

describe('getPrefetchReach', () => {
  it('keeps the prefetch window to half the image cache', async () => {
    const { getPrefetchReach } = await import('../cornerstone');
    const halfMb = 512 * 1024;

    const reach = getPrefetchReach(halfMb);

    expect((2 * reach + 1) * halfMb).toBeLessThanOrEqual(512 * 1024 * 1024);
    expect((2 * reach + 3) * halfMb).toBeGreaterThan(512 * 1024 * 1024);
  });

  it('still prefetches the neighbours of an image too big for the window', async () => {
    const { getPrefetchReach } = await import('../cornerstone');

    expect(getPrefetchReach(2 * 1024 * 1024 * 1024)).toBe(1);
    expect(getPrefetchReach(0)).toBeGreaterThan(1);
  });
});

describe('initCornerstone', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  it('sets everything up once, however often it is called', async () => {
    setPointer(false);
    const { initCornerstone } = await import('../cornerstone');

    await Promise.all([initCornerstone(), initCornerstone()]);
    await initCornerstone();

    expect(initCore).toHaveBeenCalledTimes(1);
    expect(initLoader).toHaveBeenCalledTimes(1);
    expect(addTool.mock.calls.map(([tool]) => tool.toolName)).toEqual([
      'WindowLevel',
      'Pan',
      'Zoom',
      'StackScroll',
      'Length',
      'Angle',
      'RectangleROI',
    ]);
    expect(setMaxCacheSize).toHaveBeenCalledWith(1024 * 1024 * 1024);
  });

  it('gives touch devices a smaller image cache', async () => {
    setPointer(true);
    const { initCornerstone } = await import('../cornerstone');

    await initCornerstone();

    expect(setMaxCacheSize).toHaveBeenCalledWith(256 * 1024 * 1024);
  });

  it('sends the session cookie with every image request', async () => {
    setPointer(false);
    const { initCornerstone } = await import('../cornerstone');
    await initCornerstone();
    const xhr = { withCredentials: false };

    initLoader.mock.calls[0][0].beforeSend(xhr);

    expect(xhr.withCredentials).toBe(true);
  });

  it('sends an expired session to login, but treats other image errors as failures', async () => {
    setPointer(false);
    const { initCornerstone } = await import('../cornerstone');
    await initCornerstone();
    const { errorInterceptor } = initLoader.mock.calls[0][0];

    errorInterceptor({ status: 404 });
    expect(handleUnauthorized).not.toHaveBeenCalled();
    errorInterceptor({ status: 401 });
    expect(handleUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('tries again on the next call after a failed start', async () => {
    setPointer(false);
    initCore.mockRejectedValueOnce(new Error('no WebGL'));
    const { initCornerstone } = await import('../cornerstone');

    await expect(initCornerstone()).rejects.toThrow('no WebGL');
    await initCornerstone();

    expect(initCore).toHaveBeenCalledTimes(2);
  });
});

describe('getSeriesThumbnailImageId', () => {
  it('picks the middle single-frame image, skipping multi-frame files', async () => {
    const { getSeriesThumbnailImageId } = await import('../cornerstone');

    expect(
      getSeriesThumbnailImageId(3, {
        instances: [instance(1), instance(2, 80), instance(3), instance(4)],
      })
    ).toBe('wadouri:/api/v1/imaging-studies/3/instances/3/file');
  });

  it('gives none for a series of only multi-frame files, or no files', async () => {
    const { getSeriesThumbnailImageId } = await import('../cornerstone');

    expect(
      getSeriesThumbnailImageId(3, { instances: [instance(1, 120)] })
    ).toBeNull();
    expect(getSeriesThumbnailImageId(3, { instances: [] })).toBeNull();
  });
});

describe('renderThumbnail', () => {
  const settle = () => new Promise(resolve => setTimeout(resolve, 0));
  let finish: Map<string, { resolve: () => void; reject: () => void }>;

  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    finish = new Map();
    loadImageToCanvas.mockImplementation(
      ({ imageId }: { imageId: string }) =>
        new Promise<void>((resolve, reject) =>
          finish.set(imageId, { resolve, reject })
        )
    );
  });

  it('draws a few at a time, starting the next as one finishes', async () => {
    const { renderThumbnail } = await import('../cornerstone');

    ['a', 'b', 'c'].forEach(id => renderThumbnail(id));
    await settle();
    expect(loadImageToCanvas.mock.calls.map(([o]) => o.imageId)).toEqual([
      'a',
      'b',
    ]);

    finish.get('a')!.resolve();
    await settle();
    expect(loadImageToCanvas.mock.calls.map(([o]) => o.imageId)).toEqual([
      'a',
      'b',
      'c',
    ]);
  });

  it('shares one render per image, since Cornerstone cannot run two at once', async () => {
    const { renderThumbnail } = await import('../cornerstone');

    const first = renderThumbnail('a');
    const second = renderThumbnail('a');
    await settle();
    finish.get('a')!.resolve();

    expect(await first).toBe(await second);
    expect(loadImageToCanvas).toHaveBeenCalledTimes(1);
    expect(loadImageToCanvas).toHaveBeenCalledWith(
      expect.objectContaining({ thumbnail: true, useCPURendering: false })
    );
  });

  it('tries a failed image again, and frees its place for the next', async () => {
    const { renderThumbnail } = await import('../cornerstone');

    const failed = renderThumbnail('a');
    renderThumbnail('b');
    renderThumbnail('c');
    await settle();
    finish.get('a')!.reject();
    await expect(failed).rejects.toBeUndefined();
    await settle();
    expect(loadImageToCanvas).toHaveBeenCalledTimes(3);

    renderThumbnail('a');
    finish.get('b')!.resolve();
    await settle();
    expect(loadImageToCanvas).toHaveBeenCalledTimes(4);
  });

  it('drops thumbnails still waiting when the viewer frees its memory, without loading them', async () => {
    const { renderThumbnail, releaseImageMemory } =
      await import('../cornerstone');
    renderThumbnail('a');
    renderThumbnail('b');
    const waiting = renderThumbnail('c');
    await settle();

    releaseImageMemory();
    await expect(waiting).rejects.toThrow('Thumbnail cancelled');
    finish.get('a')!.resolve();
    finish.get('b')!.resolve();
    await settle();

    expect(loadImageToCanvas.mock.calls.map(([o]) => o.imageId)).toEqual([
      'a',
      'b',
    ]);
    renderThumbnail('c');
    await settle();
    expect(loadImageToCanvas).toHaveBeenCalledTimes(3);
  });

  it('reuses a render still running when the viewer frees its memory', async () => {
    const { renderThumbnail, releaseImageMemory } =
      await import('../cornerstone');
    const first = renderThumbnail('a');
    await settle();

    releaseImageMemory();
    const again = renderThumbnail('a');
    finish.get('a')!.resolve();

    expect(await again).toBe(await first);
    expect(loadImageToCanvas).toHaveBeenCalledTimes(1);
  });

  it('draws again after the viewer frees its memory', async () => {
    const { renderThumbnail, releaseImageMemory } =
      await import('../cornerstone');
    const first = renderThumbnail('a');
    await settle();
    finish.get('a')!.resolve();
    await first;

    releaseImageMemory();
    renderThumbnail('a');
    await settle();

    expect(loadImageToCanvas).toHaveBeenCalledTimes(2);
  });
});
