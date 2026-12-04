import {
  forwardRef,
  type ForwardedRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import {
  Enums,
  RenderingEngine,
  eventTarget,
  utilities as coreUtilities,
  type Types,
} from '@cornerstonejs/core';
import {
  Enums as ToolEnums,
  PanTool,
  StackScrollTool,
  ToolGroupManager,
  WindowLevelTool,
  ZoomTool,
  utilities as toolUtilities,
} from '@cornerstonejs/tools';
import logger from '../../../../services/logger';
import {
  getPrefetchReach,
  initCornerstone,
  releaseSeriesImages,
} from './cornerstone';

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
  /** Shows the greyscale negative of what the file would show. */
  inverted: boolean;
  /** Loops through the stack, reporting each image through onIndexChange. */
  playing: boolean;
  framesPerSecond: number;
  /** Playback stopped on its own, e.g. an image could not be scrolled to. */
  onPlaybackStopped: () => void;
  label: string;
}

/** Commands that act on the view once; each does nothing until an image is shown. */
export interface DicomViewportHandle {
  /** Clears zoom, pan, rotation, flips, the window and invert; set `inverted` to false with it. */
  reset: () => void;
  rotate: () => void;
  flipHorizontal: () => void;
  flipVertical: () => void;
}

type IndexEvent = CustomEvent<{ imageIdIndex: number }>;
type ImageEvent = CustomEvent<{ imageId: string }>;

const VIEWPORT_ID = 'imaging-stack';
const QUARTER_TURN = 90;
let engineCount = 0;

type LookupTable = Parameters<
  typeof coreUtilities.invertRgbTransferFunction
>[0];

/** The GPU renderer's greyscale lookup table; undefined on the CPU renderer. */
const lookupTable = (viewport: Types.IStackViewport) => {
  const actor = viewport.getDefaultActor()?.actor as
    | {
        getProperty?: () => {
          getRGBTransferFunction?: (_index: number) => LookupTable | null;
        };
      }
    | undefined;
  return actor?.getProperty?.().getRGBTransferFunction?.(0) ?? undefined;
};

const runsBrightToDark = (table: LookupTable) => {
  const first: number[] = [];
  const last: number[] = [];
  table.getNodeValue(0, first);
  table.getNodeValue(table.getSize() - 1, last);
  return first[1] > last[1];
};

/** Inverts the shown image relative to how its file displays it, rendering only on a change. */
const applyInvert = (viewport: Types.IStackViewport, inverted: boolean) => {
  // The loader sets this for a MONOCHROME1 file, which stores a negative
  const fileInvert = Boolean(viewport.getCornerstoneImage()?.invert);
  const invert = fileInvert !== inverted;
  let changed = false;
  if (viewport.getProperties().invert !== invert) {
    viewport.setProperties({ invert });
    changed = true;
  }
  // resetProperties restores the table from before the file's invert but keeps the flag
  const table = lookupTable(viewport);
  if (table && table.getSize() > 1 && runsBrightToDark(table) !== invert) {
    coreUtilities.invertRgbTransferFunction(table);
    changed = true;
  }
  if (changed) viewport.render();
};

/** A Cornerstone stack viewport: drag for window/level, right-drag zoom, middle-drag pan, wheel scrolls. */
const DicomViewport = (
  {
    imageIds,
    index,
    onIndexChange,
    onImageFailed,
    onImageShown,
    onUnavailable,
    voiRange,
    inverted,
    playing,
    framesPerSecond,
    onPlaybackStopped,
    label,
  }: DicomViewportProps,
  ref: ForwardedRef<DicomViewportHandle>
) => {
  const elementRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<RenderingEngine | null>(null);
  const viewportRef = useRef<Types.IStackViewport | null>(null);
  const imageIdsRef = useRef(imageIds);
  const callbacks = useRef({
    onIndexChange,
    onImageFailed,
    onImageShown,
    onUnavailable,
    onPlaybackStopped,
  });
  const invertedRef = useRef(inverted);
  const [ready, setReady] = useState(false);
  // Cornerstone reads the window from the shown image, so changing it earlier throws
  const [shown, setShown] = useState(false);

  useEffect(() => {
    callbacks.current = {
      onIndexChange,
      onImageFailed,
      onImageShown,
      onUnavailable,
      onPlaybackStopped,
    };
    invertedRef.current = inverted;
  });

  useImperativeHandle(ref, () => {
    const withShown =
      (command: (_viewport: Types.IStackViewport) => void) => () => {
        const viewport = viewportRef.current;
        if (!shown || !viewport) return;
        command(viewport);
        viewport.render();
      };
    // setViewPresentation can turn a flip on but not off; setCamera does both
    const flip = (axis: 'flipHorizontal' | 'flipVertical') =>
      withShown(viewport =>
        viewport.setCamera({ [axis]: !viewport.getCamera()[axis] })
      );
    return {
      reset: withShown(viewport => {
        viewport.setViewPresentation({ rotation: 0 });
        // The CPU renderer's camera reset leaves rotation and flips alone
        viewport.setCamera({ flipHorizontal: false, flipVertical: false });
        viewport.resetCamera();
        viewport.resetProperties();
        applyInvert(viewport, false);
      }),
      rotate: withShown(viewport =>
        viewport.setViewPresentation({
          rotation: (viewport.getRotation() + QUARTER_TURN) % 360,
        })
      ),
      flipHorizontal: flip('flipHorizontal'),
      flipVertical: flip('flipVertical'),
    };
  }, [shown]);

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
      // Cornerstone restores the file's invert when an image of another size or format replaces the last
      const keepInvert = () => {
        if (viewportRef.current) {
          applyInvert(viewportRef.current, invertedRef.current);
        }
      };
      keepInvert();
      // The CPU renderer restores it only after announcing the image
      queueMicrotask(keepInvert);
      callbacks.current.onImageShown((event as IndexEvent).detail.imageIdIndex);
    };
    const handleFailure = (event: Event) => {
      const failed = imageIdsRef.current.indexOf(
        (event as ImageEvent).detail.imageId
      );
      if (failed !== -1) callbacks.current.onImageFailed(failed);
    };
    const handlePlaybackStopped = () => callbacks.current.onPlaybackStopped();
    const resizeObserver = new ResizeObserver(() =>
      engineRef.current?.resize(true, true)
    );
    const teardown = () => {
      // Both need the enabled element, so they must come before the engine goes
      if (viewportRef.current) {
        toolUtilities.cine.stopClip(element);
        toolUtilities.stackPrefetch.disable(element);
      }
      // After prefetch stops, so it cannot start loading the series again
      releaseSeriesImages(imageIdsRef.current);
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
        element.addEventListener(
          toolUtilities.cine.Events.CLIP_STOPPED,
          handlePlaybackStopped
        );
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
      element.removeEventListener(
        toolUtilities.cine.Events.CLIP_STOPPED,
        handlePlaybackStopped
      );
      eventTarget.removeEventListener(
        Enums.Events.IMAGE_LOAD_ERROR,
        handleFailure
      );
      eventTarget.removeEventListener(
        Enums.Events.IMAGE_LOAD_FAILED,
        handleFailure
      );
      teardown();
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
    // Cornerstone records the index when asked, so this skips the index it reported itself
    if (!ready || !viewport || viewport.getCurrentImageIdIndex() === index) {
      return;
    }
    viewport.setImageIdIndex(index).catch(() => undefined);
  }, [ready, index]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!shown || !viewport) return;
    if (voiRange) {
      viewport.setProperties({ voiRange });
    } else {
      viewport.resetProperties();
      // Clearing the window also restores the file's invert
      applyInvert(viewport, invertedRef.current);
    }
    viewport.render();
  }, [shown, voiRange]);

  useEffect(() => {
    const viewport = viewportRef.current;
    if (!shown || !viewport) return;
    applyInvert(viewport, inverted);
  }, [shown, inverted]);

  useEffect(() => {
    const element = elementRef.current;
    if (!shown || !element) return undefined;
    const imageBytes =
      viewportRef.current?.getCornerstoneImage()?.sizeInBytes ?? 0;
    toolUtilities.stackPrefetch.setConfiguration({
      ...toolUtilities.stackPrefetch.getConfiguration(),
      maxImagesToPrefetch: getPrefetchReach(imageBytes),
    });
    // Loading the series ahead lets the slider and cine show each image as they pass it
    toolUtilities.stackPrefetch.enable(element);
    return () => {
      if (viewportRef.current) toolUtilities.stackPrefetch.disable(element);
    };
  }, [shown]);

  useEffect(() => {
    const element = elementRef.current;
    if (!shown || !playing || !element) return undefined;
    toolUtilities.cine.playClip(element, { framesPerSecond, loop: true });
    return () => {
      if (engineRef.current) toolUtilities.cine.stopClip(element);
    };
  }, [shown, playing, framesPerSecond]);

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

export default forwardRef(DicomViewport);
