/** Flattens a DICOM tag tree into indented rows for the tag panel, and filters them. */

import type { DicomTag } from '../../../../types/imaging';

export type TagRow =
  | { kind: 'tag'; key: string; depth: number; tag: DicomTag }
  | { kind: 'item'; key: string; depth: number; number: number };

interface IndexedRow {
  row: TagRow;
  /** Rows this one sits inside, so a match keeps its sequence and item in view. */
  parents: number[];
}

/** One row per tag, with an "item" row before each sequence item's tags. */
export const flattenTags = (tags: DicomTag[]): IndexedRow[] => {
  const rows: IndexedRow[] = [];
  const walk = (
    list: DicomTag[],
    depth: number,
    parents: number[],
    path: string
  ) =>
    list.forEach((tag, position) => {
      const key = `${path}${position}`;
      const tagIndex = rows.length;
      rows.push({ row: { kind: 'tag', key, depth, tag }, parents });
      tag.items?.forEach((item, itemPosition) => {
        const itemIndex = rows.length;
        const itemKey = `${key}.${itemPosition}`;
        const itemParents = [...parents, tagIndex];
        rows.push({
          row: {
            kind: 'item',
            key: itemKey,
            depth: depth + 1,
            number: itemPosition + 1,
          },
          parents: itemParents,
        });
        walk(item, depth + 2, [...itemParents, itemIndex], `${itemKey}.`);
      });
    });
  walk(tags, 0, [], '');
  return rows;
};

const matches = (tag: DicomTag, query: string) =>
  [tag.tag, tag.keyword, tag.name, tag.value ?? ''].some(text =>
    text.toLowerCase().includes(query)
  );

/** Rows whose tag, keyword, name or value contains query, with the rows they sit inside. */
export const filterTagRows = (rows: IndexedRow[], query: string): TagRow[] => {
  const needle = query.trim().toLowerCase();
  if (!needle) return rows.map(({ row }) => row);
  const keep = new Set<number>();
  rows.forEach(({ row, parents }, index) => {
    if (row.kind !== 'tag' || !matches(row.tag, needle)) return;
    keep.add(index);
    parents.forEach(parent => keep.add(parent));
  });
  return rows.filter((_, index) => keep.has(index)).map(({ row }) => row);
};

/** Odd groups hold vendor-defined tags. */
export const isPrivateTag = (tag: DicomTag) =>
  parseInt(tag.tag.slice(0, 4), 16) % 2 === 1;
