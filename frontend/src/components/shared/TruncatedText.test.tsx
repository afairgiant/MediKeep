import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import TruncatedText from './TruncatedText';

// jsdom lays nothing out, so the sizes a browser would measure are given
const hover = (sizes: Record<string, number>) => {
  render(
    <MantineProvider>
      <TruncatedText text="Short" />
    </MantineProvider>
  );
  const line = screen.getByText('Short');
  for (const [name, value] of Object.entries(sizes)) {
    Object.defineProperty(line, name, { value });
  }
  fireEvent.mouseEnter(line);
};

describe('TruncatedText', () => {
  it.each([
    ['a line cut off below', { scrollHeight: 40, clientHeight: 20 }],
    ['a long word cut off at the side', { scrollWidth: 400, clientWidth: 300 }],
  ])('shows the whole of %s on hover, however short', async (_name, sizes) => {
    hover(sizes);

    expect(await screen.findByRole('tooltip')).toHaveTextContent('Short');
  });

  it('shows no tip when the text fits', async () => {
    hover({ scrollHeight: 21, clientHeight: 20 });
    await new Promise(resolve => setTimeout(resolve, 50));

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });
});
