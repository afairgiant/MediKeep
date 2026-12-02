import { useEffect, useRef, useState } from 'react';
import {
  Enums,
  RenderingEngine,
  cache,
  eventTarget,
  type Types,
} from '@cornerstonejs/core';
import {
  Enums as ToolEnums,
  PanTool,
  StackScrollTool,
  ToolGroupManager,
  WindowLevelTool,
  ZoomTool,
} from '@cornerstonejs/tools';
import logger from '../../../../services/logger';
import { initCornerstone } from './cornerstone';

export interface VoiRange {
  lower: number;
  upper: number;
}

interface DicomViewportProps {
  imageIds: string[];
  /** Image to show; the viewport reports its own moves through onIndexChange. */
  index: number;
  onIndexChange: (_index: number) => void;
  /** Called with the index of an image that could not be loaded or decoded. */
  onImageFailed: (_index: number) => void;
  /** Called with the index of each image once it is on screen. */
  onImageShown: (_index: number) => void;
  /** Cornerstone could not start, e.g. no WebGL and no CPU fallback. */
  onUnavailable: () => void;
  /** A fixed window, or null for the one stored in each image. */
  voiRange: VoiRange | null;
  /** Changing it resets zoom, pan and window. */
  resetKey: number;
  label: string;
}

type IndexEvent = CustomEvent<{ imageIdIndex: number }>;
type ImageEvent = CustomEvent<{ imageId: string }>;

const VIEWPORT_ID = 'imaging-stack';
let engineCount = 0;

/** A Cornerstone stack viewport: drag for window/level, right-drag zoom, middle-drag pan, wheel scrolls. */
const DicomViewport = ({
  imageIds,
  index,
  onIndexChange,
  onImageFailed,
  onImageShown,
  onUnavailable,
  voiRange,
  resetKey,
  label,
}: DicomViewportProps) => {
  const elementRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<RenderingEngine | null>(null);
  const viewportRef = useRef<Types.IStackViewport | null>(null);
  const imageIdsRef = useRef(imageIds);
  const callbacks = useRef({
    onIndexChange,
    onImageFailed,
    onImageShown,
    onUnavailable,
  });
  const [ready, setReady] = useState(false);
  // Cornerstone reads the window from the shown image, so changing it earlier throws
  const [shown, setShown] = useState(false);

  useEffect(() => {
    callbacks.current = {
      onIndexChange,
      onImageFailed,
      onImageShown,
      onUnavailable,
    };
  });

  useEffect(() => {
    const element = elementRef.current;
    if (!element) return undefined;
    let cancelled = false;
    const engineId = `imaging-viewer-${++engineCount}`;

    const handleIndex = (event: Event) =>
      callbacks.current.onIndexChange(
        (event as IndexEvent).detail.imageIdIndex
      );
    const handleShown = (event: Event) => {
      setShown(true);
      callbacks.current.onImageShown((event as IndexEvent).detail.imageIdIndex);
    };
    const handleFailure = (event: Event) => {
      const failed = imageIdsRef.current.indexOf(
        (event as ImageEvent).detail.imageId
      );
      if (failed !== -1) callbacks.current.onImageFailed(failed);
    };
    const resizeObserver = new ResizeObserver(() =>
      engineRef.current?.resize(false, true)
    );
    const teardown = () => {
      ToolGroupManager.destroyToolGroup(engineId);
      engineRef.current?.destroy();
      engineRef.current = null;
      viewportRef.current = null;
    };

    initCornerstone()
      .then(() => {
        if (cancelled) return;
        const engine = new RenderingEngine(engineId);
        // Set first so a failure below still frees the engine and its WebGL context
        engineRef.current = engine;
        engine.enableElement({
          viewportId: VIEWPORT_ID,
          type: Enums.ViewportType.STACK,
          element,
        });
        const toolGroup = ToolGroupManager.createToolGroup(engineId);
        if (!toolGroup) throw new Error('Tool group already exists');
        const bindings: [string, ToolEnums.MouseBindings][] = [
          [WindowLevelTool.toolName, ToolEnums.MouseBindings.Primary],
          [PanTool.toolName, ToolEnums.MouseBindings.Auxiliary],
          [ZoomTool.toolName, ToolEnums.MouseBindings.Secondary],
          [StackScrollTool.toolName, ToolEnums.MouseBindings.Wheel],
        ];
        bindings.forEach(([toolName, mouseButton]) => {
          toolGroup.addTool(toolName);
          toolGroup.setToolActive(toolName, { bindings: [{ mouseButton }] });
        });
        toolGroup.addViewport(VIEWPORT_ID, engineId);

        viewportRef.current = engine.getViewport(
          VIEWPORT_ID
        ) as Types.IStackViewport;
        element.addEventListener(Enums.Events.PRE_STACK_NEW_IMAGE, handleIndex);
        element.addEventListener(Enums.Events.STACK_NEW_IMAGE, handleShown);
        resizeObserver.observe(element);
        setReady(true);
      })
      .catch(error => {
        teardown();
        logger.error('imaging_viewer_init_failed', {
          message: 'The DICOM viewer could not start',
          error: (error as Error)?.message,
          component: 'DicomViewport',
        });
        if (!cancelled) callbacks.current.onUnavailable();
      });

    eventTarget.addEventListener(Enums.Events.IMAGE_LOAD_ERROR, handleFailure);
    eventTarget.addEventListener(Enums.Events.IMAGE_LOAD_FAILED, handleFailure);

    return () => {
      cancelled = true;
      resizeObserver.disconnect();
      element.removeEventListener(
        Enums.Events.PRE_STACK_NEW_IMAGE,
        handleIndex
      );
      element.removeEventListener(Enums.Events.STACK_NEW_IMAGE, handleShown);
      eventTarget.removeEventListener(
        Enums.Events.IMAGE_LOAD_ERROR,
        handleFailure
      );
      eventTarget.removeEventListener(
        Enums.Events.IMAGE_LOAD_FAILED,
        handleFailure
      );
      teardown();
      // Decoded images can take hundreds of MB and nothing else frees them in this SPA
      cache.purgeCache();
    };
  }, []);

  useEffect(() => {
    imageIdsRef.current = imageIds;
    const viewport = viewportRef.current;
    if (!ready || !viewport || imageIds.length === 0) return;
    setShown(false);
    // A failed first image is reported through the load-error events
    viewport.setStack(imageIds, 0).catch(() => undefined);
  }, [ready, imageIds]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!ready || !viewport || viewport.getCurrentImageIdIndex() === index) {
      return;
    }
    viewport.setImageIdIndex(index).catch(() => undefined);
  }, [ready, index]);

  // Before the window effect, so a reset on first show does not undo a chosen window
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!shown || !viewport) return;
    viewport.resetProperties();
    viewport.resetCamera();
    viewport.render();
  }, [shown, resetKey]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!shown || !viewport) return;
    if (voiRange) {
      viewport.setProperties({ voiRange });
    } else {
      viewport.resetProperties();
    }
    viewport.render();
  }, [shown, voiRange]);

  return (
    <div
      ref={elementRef}
      role="img"
      aria-label={label}
      // Right-drag zooms, so the browser menu must not open
      onContextMenu={event => event.preventDefault()}
      style={{ width: '100%', height: '100%', minHeight: 0 }}
    />
  );
};

export default DicomViewport;
