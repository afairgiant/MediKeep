import { act, render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';

const { viewport, engine, toolGroup, initCornerstone, events, purgeCache } =
  vi.hoisted(() => {
    const viewport = {
      setStack: vi.fn(),
      setImageIdIndex: vi.fn(),
      getCurrentImageIdIndex: vi.fn(),
      setProperties: vi.fn(),
      resetProperties: vi.fn(),
      resetCamera: vi.fn(),
      render: vi.fn(),
    };
    return {
      viewport,
      engine: {
        enableElement: vi.fn(),
        getViewport: vi.fn(() => viewport),
        resize: vi.fn(),
        destroy: vi.fn(),
      },
      toolGroup: {
        addTool: vi.fn(),
        setToolActive: vi.fn(),
        addViewport: vi.fn(),
      },
      initCornerstone: vi.fn(),
      events: new EventTarget(),
      purgeCache: vi.fn(),
    };
  });

vi.mock('@cornerstonejs/core', () => ({
  RenderingEngine: vi.fn(function () {
    return engine;
  }),
  eventTarget: events,
  cache: { purgeCache },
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
}));
vi.mock('../cornerstone', () => ({ initCornerstone }));
vi.mock('../../../../../services/logger', () => ({
  default: { error: vi.fn() },
}));

import { ToolGroupManager } from '@cornerstonejs/tools';
import DicomViewport from '../DicomViewport';

const IDS = ['wadouri:a', 'wadouri:b', 'wadouri:c'];

const renderViewport = (props = {}) => {
  const callbacks = {
    onIndexChange: vi.fn(),
    onImageFailed: vi.fn(),
    onImageShown: vi.fn(),
    onUnavailable: vi.fn(),
  };
  const all = {
    imageIds: IDS,
    index: 0,
    voiRange: null,
    resetKey: 0,
    label: 'Axial, image 1 of 3',
    ...callbacks,
    ...props,
  };
  const view = render(<DicomViewport {...all} />);
  return {
    ...callbacks,
    rerender: (next = {}) =>
      view.rerender(<DicomViewport {...all} {...next} />),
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
  });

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
      ['WindowLevel', 1],
      ['Pan', 4],
      ['Zoom', 2],
      ['StackScroll', 524288],
    ]);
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

  it('leaves the window and view alone until an image is shown', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    rerender({ voiRange: { lower: -160, upper: 240 }, resetKey: 1 });
    expect(viewport.setProperties).not.toHaveBeenCalled();
    expect(viewport.resetProperties).not.toHaveBeenCalled();
    expect(viewport.resetCamera).not.toHaveBeenCalled();

    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });
    expect(viewport.setProperties).toHaveBeenCalledWith({
      voiRange: { lower: -160, upper: 240 },
    });
    // The reset on first show must come before the chosen window, not undo it
    expect(viewport.resetProperties.mock.invocationCallOrder[0]).toBeLessThan(
      viewport.setProperties.mock.invocationCallOrder[0]
    );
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

  it('resets zoom, pan and window when the reset key changes', async () => {
    const { rerender } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());
    fire(screen.getByRole('img'), 'new-image', { imageIdIndex: 0 });
    viewport.resetCamera.mockClear();

    rerender({ resetKey: 1 });

    expect(viewport.resetCamera).toHaveBeenCalled();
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

  it('frees the rendering engine and its tools when it unmounts', async () => {
    const { unmount, onImageFailed } = renderViewport();
    await waitFor(() => expect(viewport.setStack).toHaveBeenCalled());

    unmount();
    fire(events, 'load-error', { imageId: 'wadouri:a' });

    expect(engine.destroy).toHaveBeenCalled();
    expect(ToolGroupManager.destroyToolGroup).toHaveBeenCalled();
    expect(purgeCache).toHaveBeenCalled();
    expect(onImageFailed).not.toHaveBeenCalled();
  });
});
