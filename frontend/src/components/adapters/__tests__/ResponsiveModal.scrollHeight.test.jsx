import { describe, test, expect, vi } from 'vitest';
import { screen } from '@testing-library/react';
import render from '../../../test-utils/render';
import ResponsiveModal from '../ResponsiveModal';

vi.mock('../../../hooks/useResponsive', () => ({
  useResponsive: () => ({
    breakpoint: 'lg',
    deviceType: 'desktop',
    isMobile: false,
    isTablet: false,
    isDesktop: true,
    width: 1280,
    height: 600,
  }),
}));

describe('ResponsiveModal scrolling', () => {
  test('the box itself scrolls, so content cannot spill below it', () => {
    render(
      <ResponsiveModal opened onClose={() => {}} title="Confirm">
        <p>Body</p>
      </ResponsiveModal>
    );

    const dialog = screen.getByRole('dialog', { name: 'Confirm' });
    expect(dialog.style.maxHeight).not.toBe('');
    expect(dialog.style.overflow).toBe('auto');
    // An inner scroll area below the header could run past the box
    expect(dialog.querySelector('.mantine-ScrollArea-root')).toBeNull();
    expect(dialog.style.height).toBe('');
    // The title and close button stay visible while the box scrolls
    expect(screen.getByRole('banner').style.position).toBe('sticky');
  });
});
