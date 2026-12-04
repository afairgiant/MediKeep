import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { stubFullscreen } from '../../../../../test-utils/browserStubs';
import { useFullscreen } from '../useFullscreen';

let fullscreen: ReturnType<typeof stubFullscreen>;

const renderWithElement = () => {
  const element = document.createElement('div');
  const view = renderHook(() => useFullscreen<HTMLDivElement>());
  (view.result.current.ref as { current: HTMLDivElement }).current = element;
  return { ...view, element };
};

describe('useFullscreen', () => {
  beforeEach(() => {
    fullscreen = stubFullscreen();
  });

  afterEach(() => fullscreen.restore());

  it('says it is unsupported where the browser cannot do fullscreen', () => {
    fullscreen.restore();

    const { result } = renderHook(() => useFullscreen());

    expect(result.current.supported).toBe(false);
  });

  it('asks for fullscreen on its element, and leaves when already in it', () => {
    const { result, element } = renderWithElement();

    act(() => result.current.toggle());
    expect(fullscreen.requestFullscreen.mock.contexts[0]).toBe(element);
    expect(result.current.fullscreen).toBe(true);

    act(() => result.current.toggle());
    expect(fullscreen.exitFullscreen).toHaveBeenCalled();
    expect(result.current.fullscreen).toBe(false);
  });

  it('follows leaving with Esc', () => {
    const { result, element } = renderWithElement();
    act(() => fullscreen.change(element));

    act(() => fullscreen.change(null));

    expect(result.current.fullscreen).toBe(false);
  });

  it('is not fullscreen when another element is', () => {
    const { result } = renderWithElement();

    act(() => fullscreen.change(document.createElement('section')));

    expect(result.current.fullscreen).toBe(false);
  });

  it('stays as it was when the browser refuses', async () => {
    HTMLElement.prototype.requestFullscreen = vi.fn(() =>
      Promise.reject(new Error('not allowed'))
    );
    const { result } = renderWithElement();

    await act(async () => result.current.toggle());

    expect(result.current.fullscreen).toBe(false);
  });
});
