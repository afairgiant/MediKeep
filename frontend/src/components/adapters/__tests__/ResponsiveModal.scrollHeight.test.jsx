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
    height: 900,
  }),
}));

describe('ResponsiveModal scroll area', () => {
  test('caps the height instead of fixing it, so short content stays short', () => {
    render(
      <ResponsiveModal opened onClose={() => {}} title="Confirm">
        <p>Short</p>
      </ResponsiveModal>
    );

    const dialog = screen.getByRole('dialog', { name: 'Confirm' });
    const capped = dialog.querySelector('[style*="max-height"]');
    expect(capped).not.toBeNull();
    expect(capped).toContainElement(screen.getByText('Short'));
    // Nothing between the content and the dialog has a fixed height
    for (
      let el = screen.getByText('Short');
      el !== dialog;
      el = el.parentElement
    ) {
      expect(el.style.height).toBe('');
    }
  });
});
