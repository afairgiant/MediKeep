import { useMemo, type ReactNode } from 'react';
import { ActionIcon, Divider, Group, Select, Tooltip } from '@mantine/core';
import {
  IconAngle,
  IconBrightnessHalf,
  IconContrast,
  IconFlipHorizontal,
  IconFlipVertical,
  IconMaximize,
  IconMinimize,
  IconPlayerPause,
  IconPlayerPlay,
  IconRectangle,
  IconRefresh,
  IconRotateClockwise,
  IconRuler2,
  IconTags,
  IconTrash,
} from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import {
  FRAME_RATES,
  VIEWER_TOOL_KEYS,
  type PointerTool,
  type ViewerTool,
} from '../../../../constants/imagingConstants';

interface ViewerToolbarProps {
  /** Disables every tool, e.g. until the first image is on screen. */
  disabled: boolean;
  onTool: (_tool: ViewerTool) => void;
  onReset: () => void;
  /** Removes the shown series' measurements. */
  onClearMeasurements: () => void;
  /** The pointer tool shown as pressed. */
  pointerTool: PointerTool;
  tagsOpen: boolean;
  /** The tools to offer; reset and clearing measurements are always offered. */
  tools: ReadonlySet<ViewerTool>;
  inverted: boolean;
  playing: boolean;
  framesPerSecond: number;
  onFramesPerSecondChange: (_fps: number) => void;
  fullscreen: boolean;
}

const ICON_SIZE = 18;
// In fullscreen only the viewer is drawn, so anything portalled to the body would be hidden
const IN_PORTAL = false;

/** Icon buttons for the viewer's one-off and on/off tools, with tooltips naming their keys. */
const ViewerToolbar = ({
  disabled,
  onTool,
  onReset,
  onClearMeasurements,
  pointerTool,
  tagsOpen,
  tools,
  inverted,
  playing,
  framesPerSecond,
  onFramesPerSecondChange,
  fullscreen,
}: ViewerToolbarProps) => {
  const { t } = useTranslation('imaging');

  // Letters read the same everywhere; the space bar has a name in each language
  const keyName = (tool: ViewerTool) =>
    VIEWER_TOOL_KEYS[tool].key === ' '
      ? t('viewer.tools.space', 'Space')
      : VIEWER_TOOL_KEYS[tool].label;

  const speedOptions = useMemo(
    () =>
      FRAME_RATES.map(fps => ({
        value: String(fps),
        label: t('viewer.tools.fps', '{{fps}} fps', { fps }),
      })),
    [t]
  );

  const iconButton = ({
    label,
    icon,
    onClick,
    tool,
    pressed,
  }: {
    label: string;
    icon: ReactNode;
    onClick: () => void;
    /** The tool whose key the button names, if it has one. */
    tool?: ViewerTool;
    pressed?: boolean;
  }) => (
    <Tooltip
      label={tool ? `${label} (${keyName(tool)})` : label}
      withArrow
      withinPortal={IN_PORTAL}
    >
      <ActionIcon
        variant={pressed ? 'filled' : 'default'}
        size="lg"
        aria-label={label}
        aria-keyshortcuts={tool && VIEWER_TOOL_KEYS[tool].label}
        aria-pressed={pressed}
        disabled={disabled}
        onClick={onClick}
      >
        {icon}
      </ActionIcon>
    </Tooltip>
  );

  const toolButton = (
    tool: ViewerTool,
    label: string,
    icon: ReactNode,
    pressed?: boolean
  ) =>
    tools.has(tool) &&
    iconButton({ label, icon, tool, pressed, onClick: () => onTool(tool) });

  return (
    <Group
      gap={6}
      role="toolbar"
      aria-label={t('viewer.tools.label', 'Image tools')}
    >
      {toolButton(
        'windowLevel',
        t('viewer.tools.windowLevel', 'Brightness and contrast'),
        <IconBrightnessHalf size={ICON_SIZE} aria-hidden="true" />,
        pointerTool === 'windowLevel'
      )}
      {toolButton(
        'length',
        t('viewer.tools.length', 'Measure length'),
        <IconRuler2 size={ICON_SIZE} aria-hidden="true" />,
        pointerTool === 'length'
      )}
      {toolButton(
        'angle',
        t('viewer.tools.angle', 'Measure angle'),
        <IconAngle size={ICON_SIZE} aria-hidden="true" />,
        pointerTool === 'angle'
      )}
      {toolButton(
        'rectangle',
        t('viewer.tools.rectangle', 'Measure area'),
        <IconRectangle size={ICON_SIZE} aria-hidden="true" />,
        pointerTool === 'rectangle'
      )}
      {iconButton({
        label: t('viewer.tools.clearMeasurements', 'Clear measurements'),
        icon: <IconTrash size={ICON_SIZE} aria-hidden="true" />,
        onClick: onClearMeasurements,
      })}
      <Divider orientation="vertical" />
      {toolButton(
        'rotate',
        t('viewer.tools.rotate', 'Rotate'),
        <IconRotateClockwise size={ICON_SIZE} aria-hidden="true" />
      )}
      {/* Tabler names its flip icons after the mirror line, not the direction of the flip */}
      {toolButton(
        'flipHorizontal',
        t('viewer.tools.flipHorizontal', 'Flip horizontally'),
        <IconFlipVertical size={ICON_SIZE} aria-hidden="true" />
      )}
      {toolButton(
        'flipVertical',
        t('viewer.tools.flipVertical', 'Flip vertically'),
        <IconFlipHorizontal size={ICON_SIZE} aria-hidden="true" />
      )}
      {toolButton(
        'invert',
        t('viewer.tools.invert', 'Invert'),
        <IconContrast size={ICON_SIZE} aria-hidden="true" />,
        inverted
      )}
      {toolButton(
        'play',
        playing
          ? t('viewer.tools.pause', 'Pause')
          : t('viewer.tools.play', 'Play'),
        playing ? (
          <IconPlayerPause size={ICON_SIZE} aria-hidden="true" />
        ) : (
          <IconPlayerPlay size={ICON_SIZE} aria-hidden="true" />
        )
      )}
      {tools.has('play') && (
        <Select
          size="xs"
          w={90}
          aria-label={t('viewer.tools.speed', 'Playback speed')}
          data={speedOptions}
          value={String(framesPerSecond)}
          onChange={value => value && onFramesPerSecondChange(Number(value))}
          allowDeselect={false}
          disabled={disabled}
          comboboxProps={{ withinPortal: IN_PORTAL }}
        />
      )}
      {toolButton(
        'fullscreen',
        fullscreen
          ? t('viewer.tools.exitFullscreen', 'Exit fullscreen')
          : t('viewer.tools.fullscreen', 'Fullscreen'),
        fullscreen ? (
          <IconMinimize size={ICON_SIZE} aria-hidden="true" />
        ) : (
          <IconMaximize size={ICON_SIZE} aria-hidden="true" />
        )
      )}
      {toolButton(
        'tags',
        t('viewer.tools.tags', 'DICOM tags'),
        <IconTags size={ICON_SIZE} aria-hidden="true" />,
        tagsOpen
      )}
      {iconButton({
        label: t('viewer.reset', 'Reset View'),
        icon: <IconRefresh size={ICON_SIZE} aria-hidden="true" />,
        onClick: onReset,
      })}
    </Group>
  );
};

export default ViewerToolbar;
