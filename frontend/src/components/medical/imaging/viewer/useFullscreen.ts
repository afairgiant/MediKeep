import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Fullscreen for one element. `supported` is false where the browser cannot
 * do it, such as iPhone Safari; `fullscreen` also follows leaving with Esc.
 */
export const useFullscreen = <T extends HTMLElement>() => {
  const ref = useRef<T>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const supported = Boolean(document.fullscreenEnabled);

  useEffect(() => {
    const handleChange = () =>
      setFullscreen(
        ref.current !== null && document.fullscreenElement === ref.current
      );
    document.addEventListener('fullscreenchange', handleChange);
    return () => document.removeEventListener('fullscreenchange', handleChange);
  }, []);

  const toggle = useCallback(() => {
    // A refused request, e.g. without a user gesture, leaves the page as it was
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => undefined);
    } else {
      ref.current?.requestFullscreen().catch(() => undefined);
    }
  }, []);

  return { ref, fullscreen, supported, toggle };
};
