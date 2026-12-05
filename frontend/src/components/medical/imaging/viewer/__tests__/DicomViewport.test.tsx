import { createRef } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';

const {
  viewport,
  display,
  tableBrightToDark,
  lookupTable,
  invertRgbTransferFunction,
  engine,
  toolGroup,
  initCornerstone,
  events,
  cine,
  stackPrefetch,
  releaseSeriesImages,
  primaryHolders,
  annotations,
  selectedAnnotations,
  toolInstances,
} = vi.hoisted(() => {
  const viewport = {
    setStack: vi.fn(),
    setImageIdIndex: vi.fn(),
    getCurrentImageIdIndex: vi.fn(),
    getCornerstoneImage: vi.fn(),
    getProperties: vi.fn(),
    setProperties: vi.fn(),
    getRotation: vi.fn(),
    setViewPresentation: vi.fn(),
    getCamera: vi.fn(),
    setCamera: vi.fn(),
    resetProperties: vi.fn(),
    resetCamera: vi.fn(),
    render: vi.fn(),
    getDefaultActor: vi.fn(),
  };
  // GPU lookup table direction; null while it agrees with the invert flag, as Cornerstone keeps it
  const display = {
    photometric: 'MONOCHROME2',
    invert: false,
    table: null as 'brightToDark' | 'darkToBright' | null,
    flipHorizontal: false,
    flipVertical: false,
  };
  const tableBrightToDark = () =>
    display.table ? display.table === 'brightToDark' : display.invert;
  return {
    viewport,
    // What the fake viewport shows: the file's photometric interpretation, invert, table and flips
    display,
    tableBrightToDark,
    lookupTable: {
      getSize: () => 2,
      getNodeValue: (index: number, value: number[]) => {
        const bright = (index === 0) === tableBrightToDark();
        value.push(index, bright ? 1 : 0, bright ? 1 : 0, bright ? 1 : 0);
      },
    },
    invertRgbTransferFunction: vi.fn(() => {
      display.table = tableBrightToDark() ? 'darkToBright' : 'brightToDark';
    }),
    engine: {
      enableElement: vi.fn(),
      getViewport: vi.fn(() => viewport),
      resize: vi.fn(),
      destroy: vi.fn(),
    },
    toolGroup: {
      addTool: vi.fn(),
      setToolActive: vi.fn(),
      setToolPassive: vi.fn(),
      addViewport: vi.fn(),
      getToolInstance: vi.fn(),
    },
    // Tools holding the left button; Cornerstone lets several hold it until one is made passive
    primaryHolders: new Set<string>(),
    annotations: [] as {
      annotationUID: string;
      metadata: { referencedImageId: string };
    }[],
    selectedAnnotations: [] as string[],
    // Only the measurement tools can be part-way through drawing
    toolInstances: {
      WindowLevel: {},
      Length: { cancel: vi.fn() },
      Angle: { cancel: vi.fn() },
      RectangleROI: { cancel: vi.fn() },
    } as Record<string, { cancel?: ReturnType<typeof vi.fn> }>,
    initCornerstone: vi.fn(),
    releaseSeriesImages: vi.fn(),
    events: new EventTarget(),
    cine: {
      playClip: vi.fn(),
      stopClip: vi.fn(),
      Events: { CLIP_STOPPED: 'clip-stopped' },
    },
    stackPrefetch: {
      enable: vi.fn(),
      disable: vi.fn(),
      getConfiguration: vi.fn(() => ({ preserveExistingPool: true })),
      setConfiguration: vi.fn(),
    },
  };
});

vi.mock('@cornerstonejs/core', () => ({
  RenderingEngine: vi.fn(function () {
    return engine;
  }),
  eventTarget: events,
  utilities: { invertRgbTransferFunction },
  Enums: {
    ViewportType: { STACK: 'stack' },
    Events: {
      PRE_STACK_NEW_IMAGE: 'pre-new-image',
      STACK_NEW_IMAGE: 'new-image',
      IMAGE_LOAD_ERROR: 'load-error',
      IMAGE_LOAD_FAILED: 'load-failed',
    },
  },
}));
vi.mock('@cornerstonejs/tools', () => ({
  annotation: {
    state: {
      getAllAnnotations: () => annotations,
      getAnnotation: (uid: string) =>
        annotations.find(item => item.annotationUID === uid),
      removeAnnotation: (uid: string) => {
        const at = annotations.findIndex(item => item.annotationUID === uid);
        if (at !== -1) annotations.splice(at, 1);
      },
    },
    selection: {
      getAnnotationsSelected: () => selectedAnnotations,
      deselectAnnotation: () => selectedAnnotations.splice(0),
    },
  },
  AngleTool: { toolName: 'Angle' },
  LengthTool: { toolName: 'Length' },
  RectangleROITool: { toolName: 'RectangleROI' },
  Enums: {
    MouseBindings: { Primary: 1, Secondary: 2, Auxiliary: 4, Wheel: 524288 },
  },
  ToolGroupManager: {
    createToolGroup: vi.fn(() => toolGroup),
    destroyToolGroup: vi.fn(),
  },
  PanTool: { toolName: 'Pan' },
  StackScrollTool: { toolName: 'StackScroll' },
  WindowLevelTool: { toolName: 'WindowLevel' },
  ZoomTool: { toolName: 'Zoom' },
  utilities: { cine, stackPrefetch },
}));
vi.mock('../cornerstone', () => ({
  initCornerstone,
  releaseSeriesImages,
  getPrefetchReach: (imageBytes: number) => `reach-for-${imageBytes}`,
}));
vi.mock('../../../../../services/logger', () => ({
  default: { error: vi.fn() },
}));

import { ToolGroupManager } from '@cornerstonejs/tools';
import DicomViewport, { type DicomViewportHandle } from '../DicomViewport';

const IDS = ['wadouri:a', 'wadouri:b', 'wadouri:c'];

const renderViewport = (props = {}) => {
  const callbacks = {
    onIndexChange: vi.fn(),
    onImageFailed: vi.fn(),
    onImageShown: vi.fn(),
    onUnavailable: vi.fn(),
    onPlaybackStopped: vi.fn(),
  };
  const all = {
    imageIds: IDS,
    index: 0,
    voiRange: null,
    inverted: false,
    playing: false,
    framesPerSecond: 15,
    pointerTool: 'windowLevel' as const,
    label: 'Axial, image 1 of 3',
    ...callbacks,
    ...props,
  };
  const ref = createRef<DicomViewportHandle>();
  const view = render(<DicomViewport ref={ref} {...all} />);
  return {
    ...callbacks,
    ref,
    rerender: (next = {}) =>
      view.rerender(<DicomViewport ref={ref} {...all} {...next} />),
    unmount: view.unmount,
  };
};

const fire = (target: EventTarget, type: string, detail: unknown) =>
  act(() => {
    target.dispatchEvent(new CustomEvent(type, { detail }));
  });

describe('DicomViewport', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    initCornerstone.mockResolvedValue(undefined);
    viewport.setStack.mockResolvedValue('wadouri:a');
    viewport.setImageIdIndex.mockResolvedValue('wadouri:b');
    viewport.getCurrentImageIdIndex.mockReturnValue(0);
    display.photometric = 'MONOCHROME2';
    display.invert = false;
    display.table = null;
    viewport.getDefaultActor.mockReturnValue({
      actor: {
        getProperty: () => ({ getRGBTransferFunction: () => lookupTable }),
      },
    });
    // Shaped like the DICOM loader's image, which keeps the interpretation on the frame
    viewport.getCornerstoneImage.mockImplementation(() => ({
      invert: display.photometric === 'MONOCHROME1',
      sizeInBytes: 512,
      imageFrame: { photometricInterpretation: display.photometric },
    }));
    viewport.getProperties.mockImplementation(() => ({
      invert: display.invert,
    }));
    // Like Cornerstone, a change of flag turns the table round whatever way it runs
    viewport.setProperties.mockImplementation((props: { invert?: boolean }) => {
      if (props.invert === undefined || props.invert === display.invert) return;
      if (display.table) {
        display.table =
          display.table === 'brightToDark' ? 'darkToBright' : 'brightToDark';
      }
      display.invert = props.invert;
    });
    // Like Cornerstone, the table goes back to how it was before the file's invert
    viewport.resetProperties.mockImplementation(() => {
      display.invert = display.photometric === 'MONOCHROME1';
      display.table = 'darkToBright';
    });
    viewport.getRotation.mockReturnValue(0);
    display.flipHorizontal = false;
    display.flipVertical = false;
    viewport.getCamera.mockImplementation(() => ({
      flipHorizontal: display.flipHorizontal,
      flipVertical: display.flipVertical,
    }));
    viewport.setCamera.mockImplementation(
      (camera: { flipHorizontal?: boolean; flipVertical?: boolean }) =>
        Object.assign(display, camera)
    );
    primaryHolders.clear();
    toolGroup.setToolActive.mockImplementation(
      (name: string, options: { bindings: { mouseButton: number }[] }) => {
        if (options.bindings.some(binding => binding.mouseButton === 1)) {
          primaryHolders.add(name);
        }
      }
    );
    toolGroup.setToolPassive.mockImplementation((name: string) =>
      primaryHolders.delete(name)
    );
    annotations.splice(0);
    selectedAnnotations.splice(0);
    toolGroup.getToolInstance.mockImplementation(
      (name: string) => toolInstances[name]
    );
  });

  const showFirstImage = async (props = {}) => {
    const view = renderViewport(props);
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });
    return view;
  };

  it('shows the stack with window/level, pan, zoom and wheel scrolling bound', async () => {
    renderViewport();

    await waitFor(() => expect(viewport.setStack).toHaveBeenCalledWith(IDS, 0));
    expect(engine.enableElement).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'stack',
        element: screen.getByRole('img', { name: 'Axial, image 1 of 3' }),
      })
    );
    expect(
      toolGroup.setToolActive.mock.calls.map(([name, options]) => [
        name,
        options.bindings[0].mouseButton,
      ])
    ).toEqual([
      ['Pan', 4],
      ['Zoom', 2],
      ['StackScroll', 524288],
      ['WindowLevel', 1],
    ]);
    expect([...primaryHolders]).toEqual(['WindowLevel']);
  });

  it('gives the left button to the chosen measurement tool alone, and back', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(primaryHolders.has('WindowLevel')).toBe(true));

    rerender({ pointerTool: 'length' });
    expect([...primaryHolders]).toEqual(['Length']);
    rerender({ pointerTool: 'angle' });
    expect([...primaryHolders]).toEqual(['Angle']);
    rerender({ pointerTool: 'rectangle' });
    expect([...primaryHolders]).toEqual(['RectangleROI']);
    rerender({ pointerTool: 'windowLevel' });
    expect([...primaryHolders]).toEqual(['WindowLevel']);
  });

  it('keeps every measurement tool in the group, so earlier measurements stay shown', async () => {
    renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    const added = toolGroup.addTool.mock.calls.map(([name]) => name);
    expect(added).toEqual(
      expect.arrayContaining(['Length', 'Angle', 'RectangleROI'])
    );
  });

  it("clears only this series' measurements", async () => {
    const { ref } = await showFirstImage();
    annotations.push(
      { annotationUID: 'here', metadata: { referencedImageId: IDS[1] } },
      { annotationUID: 'elsewhere', metadata: { referencedImageId: 'other' } }
    );

    act(() => ref.current!.clearMeasurements());

    expect(annotations.map(item => item.annotationUID)).toEqual(['elsewhere']);
    expect(viewport.render).toHaveBeenCalled();
  });

  it('ends a half-drawn measurement before handing the left button to another tool', async () => {
    const { rerender } = renderViewport({ pointerTool: 'angle' });
    await waitFor(() => expect(primaryHolders.has('Angle')).toBe(true));
    toolInstances.Angle.cancel!.mockClear();
    toolGroup.setToolPassive.mockClear();

    rerender({ pointerTool: 'length' });

    expect(toolInstances.Angle.cancel).toHaveBeenCalledWith(
      screen.getByRole('img')
    );
    expect(
      toolInstances.Angle.cancel!.mock.invocationCallOrder[0]
    ).toBeLessThan(toolGroup.setToolPassive.mock.invocationCallOrder[0]);
  });

  it('ends a half-drawn measurement before removing measurements', async () => {
    const { ref } = await showFirstImage();
    annotations.push({
      annotationUID: 'half',
      metadata: { referencedImageId: IDS[0] },
    });
    const removeSpy = vi.spyOn(annotations, 'splice');
    toolInstances.Angle.cancel!.mockClear();

    act(() => ref.current!.clearMeasurements());

    expect(
      toolInstances.Angle.cancel!.mock.invocationCallOrder[0]
    ).toBeLessThan(removeSpy.mock.invocationCallOrder[0]);
    removeSpy.mockRestore();
  });

  it('forgets the selection when it closes, so Delete on the next series cannot reach it', async () => {
    const { unmount } = await showFirstImage();
    selectedAnnotations.push('picked');

    unmount();

    expect(selectedAnnotations).toEqual([]);
  });

  it('removes the selected measurements and keeps the rest', async () => {
    const { ref } = await showFirstImage();
    annotations.push(
      { annotationUID: 'kept', metadata: { referencedImageId: IDS[0] } },
      { annotationUID: 'picked', metadata: { referencedImageId: IDS[0] } }
    );
    selectedAnnotations.push('picked');

    act(() => ref.current!.deleteSelectedMeasurements());

    expect(annotations.map(item => item.annotationUID)).toEqual(['kept']);
  });

  it('moves to the requested image', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    rerender({ index: 2 });

    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(2);
  });

  it('reports images it moves to itself, such as by wheel', async () => {
    const { onIndexChange } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    const element = screen.getByRole('img');

    fire(element, 'pre-new-image', { imageIdIndex: 1 });
    fire(element, 'new-image', { imageIdIndex: 1 });

    expect(onIndexChange.mock.calls).toEqual([[1]]);
  });

  it('reports each image once it is on screen', async () => {
    const { onImageShown } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    const element = screen.getByRole('img');

    fire(element, 'pre-new-image', { imageIdIndex: 1 });
    fire(element, 'new-image', { imageIdIndex: 1 });

    expect(onImageShown.mock.calls).toEqual([[1]]);
  });

  it('reports a failed image by its index and ignores images it does not show', async () => {
    const { onImageFailed } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    fire(events, 'load-error', { imageId: 'wadouri:c' });
    fire(events, 'load-failed', { imageId: 'wadouri:elsewhere' });

    expect(onImageFailed.mock.calls).toEqual([[2]]);
  });

  it('asks again for an image it has not shown, such as one that failed', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    rerender({ index: 2 });
    rerender({ index: 1 });
    viewport.getCurrentImageIdIndex.mockReturnValue(1);
    viewport.setImageIdIndex.mockClear();

    rerender({ index: 2 });

    expect(viewport.setImageIdIndex).toHaveBeenCalledWith(2);
  });

  it('does not ask for the image already on screen', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    viewport.getCurrentImageIdIndex.mockReturnValue(2);

    rerender({ index: 2 });

    expect(viewport.setImageIdIndex).not.toHaveBeenCalled();
  });

  it('leaves the window and view alone until an image is shown', async () => {
    const { rerender, ref } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    rerender({ voiRange: { lower: -160, upper: 240 }, inverted: true });
    act(() => {
      ref.current!.reset();
      ref.current!.rotate();
    });
    expect(viewport.setProperties).not.toHaveBeenCalled();
    expect(viewport.resetProperties).not.toHaveBeenCalled();
    expect(viewport.resetCamera).not.toHaveBeenCalled();
    expect(viewport.setViewPresentation).not.toHaveBeenCalled();
    expect(viewport.setCamera).not.toHaveBeenCalled();

    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });
    expect(viewport.setProperties).toHaveBeenCalledWith({
      voiRange: { lower: -160, upper: 240 },
    });
    expect(display.invert).toBe(true);
  });

  it('applies a fixed window, and returns to the stored one when cleared', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });

    rerender({ voiRange: { lower: -160, upper: 240 } });
    expect(viewport.setProperties).toHaveBeenCalledWith({
      voiRange: { lower: -160, upper: 240 },
    });

    viewport.resetProperties.mockClear();
    rerender({ voiRange: null });
    expect(viewport.resetProperties).toHaveBeenCalled();
  });

  it('resets zoom, pan, rotation, flips, window and invert', async () => {
    display.photometric = 'MONOCHROME1';
    const { ref, rerender } = await showFirstImage({ inverted: true });
    expect(display.invert).toBe(false);
    act(() => {
      ref.current!.flipHorizontal();
      ref.current!.flipVertical();
    });

    act(() => ref.current!.reset());
    rerender({ inverted: false });

    expect(viewport.setViewPresentation).toHaveBeenCalledWith({ rotation: 0 });
    expect(display.flipHorizontal).toBe(false);
    expect(display.flipVertical).toBe(false);
    expect(viewport.resetCamera).toHaveBeenCalled();
    expect(viewport.resetProperties).toHaveBeenCalled();
    // Back to how the file shows it, a negative stored as one
    expect(display.invert).toBe(true);
    expect(viewport.render).toHaveBeenCalled();
  });

  it('shows a negative-stored image positive again after reset', async () => {
    display.photometric = 'MONOCHROME1';
    display.invert = true;
    const { ref } = await showFirstImage();

    act(() => ref.current!.reset());

    expect(display.invert).toBe(true);
    expect(tableBrightToDark()).toBe(true);
  });

  it('shows a negative-stored image positive again when the window preset is cleared', async () => {
    display.photometric = 'MONOCHROME1';
    display.invert = true;
    const { rerender } = await showFirstImage({
      voiRange: { lower: -160, upper: 240 },
    });

    rerender({ voiRange: null });

    expect(tableBrightToDark()).toBe(true);
  });

  it('leaves a table that already agrees alone', async () => {
    const { ref } = await showFirstImage();
    display.table = null;
    viewport.resetProperties.mockImplementation(() => undefined);

    act(() => ref.current!.reset());

    expect(invertRgbTransferFunction).not.toHaveBeenCalled();
  });

  it('rotates a quarter turn clockwise, wrapping at a full turn', async () => {
    const { ref } = await showFirstImage();
    viewport.getRotation.mockReturnValue(270);

    act(() => ref.current!.rotate());

    expect(viewport.setViewPresentation).toHaveBeenCalledWith({ rotation: 0 });
  });

  it('flips each way, and back again', async () => {
    const { ref } = await showFirstImage();

    act(() => ref.current!.flipHorizontal());
    expect(display).toMatchObject({
      flipHorizontal: true,
      flipVertical: false,
    });

    act(() => ref.current!.flipVertical());
    act(() => ref.current!.flipHorizontal());
    expect(display).toMatchObject({
      flipHorizontal: false,
      flipVertical: true,
    });

    act(() => ref.current!.flipVertical());
    expect(display.flipVertical).toBe(false);
  });

  it('inverts relative to the file, so an image stored as a negative turns positive', async () => {
    display.photometric = 'MONOCHROME1';
    display.invert = true;
    const { rerender } = await showFirstImage();
    expect(display.invert).toBe(true);

    rerender({ inverted: true });

    expect(display.invert).toBe(false);
  });

  it('keeps the invert when a later image makes Cornerstone restore the file invert', async () => {
    display.photometric = 'MONOCHROME1';
    const { onImageShown } = await showFirstImage({ inverted: true });
    expect(display.invert).toBe(false);

    // An image of another size rebuilds the display, which inverts a MONOCHROME1 image again
    display.invert = true;
    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 1 });

    expect(display.invert).toBe(false);
    expect(onImageShown).toHaveBeenLastCalledWith(1);
  });

  it('keeps the invert when the CPU renderer resets the display after announcing an image', async () => {
    const { rerender } = await showFirstImage();
    rerender({ inverted: true });

    await act(async () => {
      screen
        .getByRole('img')
        .dispatchEvent(
          new CustomEvent('new-image', { detail: { imageIdIndex: 1 } })
        );
      // Its defaults for an image of another size
      display.invert = false;
    });

    expect(display.invert).toBe(true);
  });

  it('follows each image, not only the first, when files in a series differ', async () => {
    const { rerender } = await showFirstImage();
    rerender({ inverted: true });
    expect(display.invert).toBe(true);

    display.photometric = 'MONOCHROME1';
    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 1 });

    expect(display.invert).toBe(false);
  });

  it('keeps the invert when returning to the file window', async () => {
    const { rerender } = await showFirstImage({
      inverted: true,
      voiRange: { lower: -160, upper: 240 },
    });

    rerender({ inverted: true, voiRange: null });

    expect(viewport.resetProperties).toHaveBeenCalled();
    expect(display.invert).toBe(true);
  });

  it('plays the stack at the chosen speed, and stops when asked', async () => {
    const { rerender } = await showFirstImage();
    const element = screen.getByRole('img');
    expect(cine.playClip).not.toHaveBeenCalled();

    rerender({ playing: true, framesPerSecond: 24 });
    expect(cine.playClip).toHaveBeenCalledWith(element, {
      framesPerSecond: 24,
      loop: true,
    });

    rerender({ playing: false });
    expect(cine.stopClip).toHaveBeenCalledWith(element);
  });

  it('does not play before an image is shown', async () => {
    renderViewport({ playing: true });
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    expect(cine.playClip).not.toHaveBeenCalled();
  });

  it('reports playback that stops on its own', async () => {
    const { onPlaybackStopped } = await showFirstImage({ playing: true });

    fire(screen.getByRole('img'), 'clip-stopped', {});

    expect(onPlaybackStopped).toHaveBeenCalled();
  });

  it('stops playback before freeing the engine when it unmounts', async () => {
    const { unmount } = await showFirstImage({ playing: true });

    unmount();

    expect(cine.stopClip).toHaveBeenCalled();
    expect(cine.stopClip.mock.invocationCallOrder[0]).toBeLessThan(
      engine.destroy.mock.invocationCallOrder[0]
    );
  });

  it('loads the rest of the series ahead once an image is shown', async () => {
    renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    expect(stackPrefetch.enable).not.toHaveBeenCalled();

    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });

    expect(stackPrefetch.enable).toHaveBeenCalledWith(screen.getByRole('img'));
  });

  it('loads ahead only as far as images the size of the shown one fit', async () => {
    await showFirstImage();

    expect(stackPrefetch.setConfiguration).toHaveBeenCalledWith({
      preserveExistingPool: true,
      maxImagesToPrefetch: 'reach-for-512',
    });
    expect(
      stackPrefetch.setConfiguration.mock.invocationCallOrder[0]
    ).toBeLessThan(stackPrefetch.enable.mock.invocationCallOrder[0]);
  });

  it('loads ahead in the new series once it changes', async () => {
    const { rerender } = await showFirstImage();

    rerender({ imageIds: ['wadouri:x', 'wadouri:y'] });
    expect(stackPrefetch.disable).toHaveBeenCalledTimes(1);
    expect(stackPrefetch.enable).toHaveBeenCalledTimes(1);

    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });
    expect(stackPrefetch.enable).toHaveBeenCalledTimes(2);
  });

  it('stops loading ahead before freeing the engine when it unmounts', async () => {
    const { unmount } = await showFirstImage();

    unmount();

    expect(stackPrefetch.disable).toHaveBeenCalled();
    expect(stackPrefetch.disable.mock.invocationCallOrder[0]).toBeLessThan(
      engine.destroy.mock.invocationCallOrder[0]
    );
  });

  it('frees its series once loading ahead has stopped', async () => {
    const { unmount } = await showFirstImage();
    expect(releaseSeriesImages).not.toHaveBeenCalled();

    unmount();

    expect(releaseSeriesImages).toHaveBeenCalledWith(IDS);
    expect(stackPrefetch.disable.mock.invocationCallOrder[0]).toBeLessThan(
      releaseSeriesImages.mock.invocationCallOrder[0]
    );
  });

  it('says so when Cornerstone cannot start', async () => {
    initCornerstone.mockRejectedValue(new Error('no WebGL'));
    const { onUnavailable } = renderViewport();

    await waitFor(() => expect(onUnavailable).toHaveBeenCalled());
    expect(engine.enableElement).not.toHaveBeenCalled();
  });

  it('frees the rendering engine when setting it up fails part way', async () => {
    engine.enableElement.mockImplementationOnce(() => {
      throw new Error('no WebGL context');
    });
    const { onUnavailable } = renderViewport();

    await waitFor(() => expect(onUnavailable).toHaveBeenCalled());
    expect(engine.destroy).toHaveBeenCalled();
  });

  it('ends a half-drawn measurement before freeing the engine, so the mouse keeps working', async () => {
    const { unmount } = await showFirstImage();
    toolInstances.Angle.cancel!.mockClear();

    unmount();

    expect(toolInstances.Angle.cancel).toHaveBeenCalled();
    expect(
      toolInstances.Angle.cancel!.mock.invocationCallOrder[0]
    ).toBeLessThan(engine.destroy.mock.invocationCallOrder[0]);
  });

  it('asks every measurement tool to end its drawing on unmount, even with no measurements left', async () => {
    const { unmount } = await showFirstImage();
    const element = screen.getByRole('img');

    unmount();

    expect(annotations).toEqual([]);
    for (const name of ['Length', 'Angle', 'RectangleROI']) {
      expect(toolInstances[name].cancel).toHaveBeenCalledWith(element);
    }
  });

  it('frees the rendering engine and its tools when it unmounts', async () => {
    const { unmount, onImageFailed } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    unmount();
    fire(events, 'load-error', { imageId: 'wadouri:a' });

    expect(engine.destroy).toHaveBeenCalled();
    expect(ToolGroupManager.destroyToolGroup).toHaveBeenCalled();
    expect(onImageFailed).not.toHaveBeenCalled();
  });
});
