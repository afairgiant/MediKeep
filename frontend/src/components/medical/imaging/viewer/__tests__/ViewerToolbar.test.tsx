import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { describe, it, expect, vi } from 'vitest';

const KEYS = vi.hoisted(() => ({
  'viewer.tools.play': 'Abspielen',
  'viewer.tools.space': 'Leertaste',
}));

vi.mock('react-i18next', async () => {
  const { i18nKeyMock } = await vi.importActual<
    typeof import('../../../../../test-utils/i18nKeyMock')
  >('../../../../../test-utils/i18nKeyMock');
  return i18nKeyMock(KEYS);
});

import {
  VIEWER_TOOL_KEYS,
  type ViewerTool,
} from '../../../../../constants/imagingConstants';
import ViewerToolbar from '../ViewerToolbar';

const ALL_TOOLS = Object.keys(VIEWER_TOOL_KEYS) as ViewerTool[];

const renderToolbar = (props = {}) => {
  const handlers = {
    onTool: vi.fn(),
    onReset: vi.fn(),
    onClearMeasurements: vi.fn(),
    onFramesPerSecondChange: vi.fn(),
  };
  render(
    <MantineProvider>
      <ViewerToolbar
        disabled={false}
        tools={new Set(ALL_TOOLS)}
        inverted={false}
        playing={false}
        framesPerSecond={15}
        fullscreen={false}
        pointerTool="windowLevel"
        tagsOpen={false}
        {...handlers}
        {...props}
      />
    </MantineProvider>
  );
  return handlers;
};

describe('ViewerToolbar', () => {
  it('runs each tool, and resets', async () => {
    const { onTool, onReset } = renderToolbar();

    for (const name of [
      'Rotate',
      'Flip horizontally',
      'Flip vertically',
      'Invert',
      'Abspielen',
      'Fullscreen',
      'DICOM tags',
    ]) {
      await userEvent.click(screen.getByRole('button', { name }));
    }
    await userEvent.click(screen.getByRole('button', { name: 'Reset View' }));

    expect(onTool.mock.calls.map(([tool]) => tool)).toEqual([
      'rotate',
      'flipHorizontal',
      'flipVertical',
      'invert',
      'play',
      'fullscreen',
      'tags',
    ]);
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it('picks a pointer tool, shows the chosen one as pressed, and clears measurements', async () => {
    const { onTool, onClearMeasurements } = renderToolbar({
      pointerTool: 'angle',
    });

    for (const name of [
      'Brightness and contrast',
      'Measure length',
      'Measure angle',
      'Measure area',
    ]) {
      await userEvent.click(screen.getByRole('button', { name }));
    }
    await userEvent.click(
      screen.getByRole('button', { name: 'Clear measurements' })
    );

    expect(onTool.mock.calls.map(([name]) => name)).toEqual([
      'windowLevel',
      'length',
      'angle',
      'rectangle',
    ]);
    expect(onClearMeasurements).toHaveBeenCalledTimes(1);
    expect(
      screen
        .getAllByRole('button', { pressed: true })
        .map(button => button.getAttribute('aria-label'))
    ).toEqual(['Measure angle']);
    expect(
      screen.getByRole('button', { name: 'Measure length' })
    ).toHaveAttribute('aria-keyshortcuts', 'L');
  });

  it('names each key for assistive tech', () => {
    renderToolbar();

    expect(screen.getByRole('button', { name: 'Rotate' })).toHaveAttribute(
      'aria-keyshortcuts',
      'R'
    );
    expect(screen.getByRole('button', { name: 'Abspielen' })).toHaveAttribute(
      'aria-keyshortcuts',
      'Space'
    );
  });

  it('names the space bar in the reader’s language in the tooltip', async () => {
    renderToolbar();

    await userEvent.hover(screen.getByRole('button', { name: 'Abspielen' }));

    expect(
      await screen.findByText('Abspielen (Leertaste)')
    ).toBeInTheDocument();
  });

  it('shows the tag panel button as pressed while the panel is open', () => {
    renderToolbar({ tagsOpen: true });

    expect(screen.getByRole('button', { name: 'DICOM tags' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    expect(screen.getByRole('button', { name: 'DICOM tags' })).toHaveAttribute(
      'aria-keyshortcuts',
      'T'
    );
  });

  it('shows invert as pressed while on', () => {
    renderToolbar({ inverted: true });

    expect(screen.getByRole('button', { name: 'Invert' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
  });

  it('offers pause while playing, and exit while fullscreen', () => {
    renderToolbar({ playing: true, fullscreen: true });

    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Exit fullscreen' })
    ).toBeInTheDocument();
  });

  it('changes the playback speed', async () => {
    const { onFramesPerSecondChange } = renderToolbar();

    await userEvent.click(
      screen.getByRole('textbox', { name: 'Playback speed' })
    );
    // The key-table mock leaves {{fps}} unfilled, so pick the fourth speed by position
    const options = await screen.findAllByRole('option', { hidden: true });
    await userEvent.click(options[3]);

    expect(onFramesPerSecondChange).toHaveBeenCalledWith(24);
  });

  it('hides playback and fullscreen where they do not apply', () => {
    renderToolbar({
      tools: new Set(
        ALL_TOOLS.filter(tool => tool !== 'play' && tool !== 'fullscreen')
      ),
    });

    expect(screen.queryByRole('button', { name: 'Abspielen' })).toBeNull();
    expect(
      screen.queryByRole('textbox', { name: 'Playback speed' })
    ).toBeNull();
    expect(screen.queryByRole('button', { name: 'Fullscreen' })).toBeNull();
  });

  it('disables every tool, the speed and reset together', () => {
    renderToolbar({ disabled: true });

    screen
      .getAllByRole('button')
      .forEach(button => expect(button).toBeDisabled());
    expect(
      screen.getByRole('textbox', { name: 'Playback speed' })
    ).toBeDisabled();
  });
});
