import { describe, it, expect } from 'vitest';
import { getNavigationSections } from './navigation.config';

const DROPDOWN_VIEWPORTS = ['tablet', 'laptop', 'desktop'];
const ALL_VIEWPORTS = ['mobile', ...DROPDOWN_VIEWPORTS];

const sectionsWith = (viewport: string, isAdmin: boolean, path: string) =>
  Object.entries(getNavigationSections(viewport, isAdmin)).flatMap(
    ([key, section]) =>
      section.items.filter(item => item.path === path).map(() => key)
  );

describe('getNavigationSections', () => {
  it.each(ALL_VIEWPORTS)(
    'leaves Settings to the account menu on %s',
    viewport => {
      expect(sectionsWith(viewport, false, '/settings')).toEqual([]);
      expect(sectionsWith(viewport, true, '/settings')).toEqual([]);
    }
  );

  it.each(DROPDOWN_VIEWPORTS)(
    'puts Admin Dashboard in Tools for admins only on %s',
    viewport => {
      expect(sectionsWith(viewport, true, '/admin')).toEqual(['tools']);
      // Checked after the admin call: the shared config must not be mutated
      expect(sectionsWith(viewport, false, '/admin')).toEqual([]);
    }
  );

  it('lists Admin Dashboard once on mobile, under Administration', () => {
    expect(sectionsWith('mobile', true, '/admin')).toEqual(['admin']);
    expect(sectionsWith('mobile', false, '/admin')).toEqual([]);
  });
});
