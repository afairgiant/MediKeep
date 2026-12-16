import { describe, it, expect } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useFiltering } from '../useFiltering';

interface Row {
  id: number;
  kind: string | string[];
}

interface Filtering {
  filteredData: Row[];
  updateFilter: (_key: string, _value: string) => void;
}

const filterByType = (data: Row[], type: string) => {
  const { result } = renderHook(
    () => useFiltering(data, { typeField: 'kind' }) as Filtering
  );
  act(() => result.current.updateFilter('type', type));
  return result.current.filteredData.map(item => item.id);
};

describe('useFiltering type filter', () => {
  it('matches a single value exactly', () => {
    const data = [
      { id: 1, kind: 'CT' },
      { id: 2, kind: 'MR' },
    ];

    expect(filterByType(data, 'CT')).toEqual([1]);
  });

  it('matches a list value when the list contains the type', () => {
    const data = [
      { id: 1, kind: ['CT', 'SR'] },
      { id: 2, kind: ['MR'] },
      { id: 3, kind: [] },
    ];

    expect(filterByType(data, 'CT')).toEqual([1]);
  });
});
