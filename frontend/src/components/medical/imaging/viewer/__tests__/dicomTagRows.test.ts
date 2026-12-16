import { describe, it, expect } from 'vitest';
import type { DicomTag } from '../../../../../types/imaging';
import { filterTagRows, flattenTags, isPrivateTag } from '../dicomTagRows';

const tag = (
  code: string,
  name: string,
  value: string | null,
  items: DicomTag[][] | null = null
): DicomTag => ({
  tag: code,
  keyword: name.replace(/\W/g, ''),
  name,
  vr: items ? 'SQ' : 'LO',
  value,
  binary_length: null,
  items,
});

const TAGS = [
  tag('0008,0060', 'Modality', 'CT'),
  tag('0008,2218', 'Anatomic Region Sequence', null, [
    [
      tag('0008,0100', 'Code Value', 'T-D3000'),
      tag('0008,0104', 'Code Meaning', 'Chest'),
    ],
    [tag('0008,0104', 'Code Meaning', 'Abdomen')],
  ]),
  tag('0010,0010', "Patient's Name", 'Doe^Jane'),
];

const describeRows = (rows: ReturnType<typeof filterTagRows>) =>
  rows.map(row =>
    row.kind === 'item'
      ? `${row.depth}:item ${row.number}`
      : `${row.depth}:${row.tag.name}`
  );

describe('flattenTags', () => {
  it('lists sequence items as indented rows after their sequence', () => {
    expect(describeRows(filterTagRows(flattenTags(TAGS), ''))).toEqual([
      '0:Modality',
      '0:Anatomic Region Sequence',
      '1:item 1',
      '2:Code Value',
      '2:Code Meaning',
      '1:item 2',
      '2:Code Meaning',
      "0:Patient's Name",
    ]);
  });

  it('gives every row a distinct key', () => {
    const keys = flattenTags(TAGS).map(({ row }) => row.key);
    expect(new Set(keys).size).toBe(keys.length);
  });
});

describe('filterTagRows', () => {
  it('matches the tag number, name or value, ignoring case and spaces around', () => {
    const rows = flattenTags(TAGS);

    expect(describeRows(filterTagRows(rows, ' modality '))).toEqual([
      '0:Modality',
    ]);
    expect(describeRows(filterTagRows(rows, '0010,0010'))).toEqual([
      "0:Patient's Name",
    ]);
    expect(describeRows(filterTagRows(rows, 'jane'))).toEqual([
      "0:Patient's Name",
    ]);
  });

  it('keeps the sequence and item around a nested match', () => {
    expect(describeRows(filterTagRows(flattenTags(TAGS), 'abdomen'))).toEqual([
      '0:Anatomic Region Sequence',
      '1:item 2',
      '2:Code Meaning',
    ]);
  });

  it('returns nothing when nothing matches', () => {
    expect(filterTagRows(flattenTags(TAGS), 'zzz')).toEqual([]);
  });
});

describe('isPrivateTag', () => {
  it('treats odd groups as private', () => {
    expect(isPrivateTag(tag('0009,1010', '', null))).toBe(true);
    expect(isPrivateTag(tag('0029,0010', '', null))).toBe(true);
    expect(isPrivateTag(tag('0010,0010', '', null))).toBe(false);
  });
});
