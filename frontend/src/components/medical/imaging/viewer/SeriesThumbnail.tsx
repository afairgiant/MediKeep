import { useEffect, useRef, useState } from 'react';
import { Box, Center, Skeleton } from '@mantine/core';
import { IconPhoto, IconPhotoOff } from '@tabler/icons-react';
import { renderThumbnail } from './cornerstone';

interface SeriesThumbnailProps {
  /** The image to draw; null when the series has none worth loading. */
  imageId: string | null;
  /** Width and height in CSS pixels. */
  size: number;
}

type Status = 'waiting' | 'loading' | 'ready' | 'failed';

/** A small preview of one image, loaded once scrolled into view. Decorative: the series name labels it. */
const SeriesThumbnail = ({ imageId, size }: SeriesThumbnailProps) => {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [inView, setInView] = useState(false);
  const [status, setStatus] = useState<Status>('waiting');

  useEffect(() => {
    const box = boxRef.current;
    if (!box || typeof IntersectionObserver === 'undefined') {
      setInView(true);
      return undefined;
    }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        setInView(true);
        observer.disconnect();
      }
    });
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!imageId || !inView) return undefined;
    let cancelled = false;
    setStatus('loading');
    renderThumbnail(imageId)
      .then(source => {
        const canvas = canvasRef.current;
        if (cancelled || !canvas) return;
        const pixels = Math.round(size * (window.devicePixelRatio || 1));
        canvas.width = pixels;
        canvas.height = pixels;
        canvas.getContext('2d')?.drawImage(source, 0, 0, pixels, pixels);
        setStatus('ready');
      })
      .catch(() => {
        if (!cancelled) setStatus('failed');
      });
    return () => {
      cancelled = true;
    };
  }, [imageId, inView, size]);

  const iconSize = size / 2.5;
  return (
    <Box
      ref={boxRef}
      aria-hidden="true"
      w={size}
      h={size}
      bg="black"
      pos="relative"
      style={{ borderRadius: 4, overflow: 'hidden', flexShrink: 0 }}
    >
      <canvas
        ref={canvasRef}
        data-testid="series-thumbnail"
        style={{
          width: size,
          height: size,
          display: imageId && status === 'ready' ? 'block' : 'none',
        }}
      />
      {imageId && (status === 'waiting' || status === 'loading') && (
        <Skeleton pos="absolute" inset={0} />
      )}
      {!imageId && (
        <Center h="100%">
          <IconPhoto size={iconSize} color="var(--mantine-color-gray-6)" />
        </Center>
      )}
      {imageId && status === 'failed' && (
        <Center h="100%">
          <IconPhotoOff size={iconSize} color="var(--mantine-color-gray-6)" />
        </Center>
      )}
    </Box>
  );
};

export default SeriesThumbnail;
