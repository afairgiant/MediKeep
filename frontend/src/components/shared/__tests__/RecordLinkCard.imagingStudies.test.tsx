import { beforeEach, describe, expect, it, vi } from 'vitest';
import '@testing-library/jest-dom';

import render, { screen } from '../../../test-utils/render';
import RecordLinkCard from '../RecordLinkCard';
import { InlineCreateProvider } from '../../../contexts/InlineCreateContext';

const api = vi.hoisted(() => ({
  getRecordImagingStudyLinks: vi.fn(),
  getImagingStudyLinks: vi.fn(),
  getMedicationConditions: vi.fn(),
  getPatientImagingStudies: vi.fn(),
  getPatientProcedures: vi.fn(),
  getPatientConditions: vi.fn(),
}));
vi.mock('../../../services/api', () => ({ apiService: api }));
vi.mock('../../../services/api/symptomApi', () => ({ symptomApi: {} }));
vi.mock('../../../hooks/usePatientPermissions', () => ({
  usePatientPermissions: () => ({ canCreate: true, isViewOnly: false }),
}));
vi.mock('../../../services/logger', () => ({
  default: { info: vi.fn(), error: vi.fn(), warn: vi.fn(), debug: vi.fn() },
}));

// Shaped like ImagingStudyLinkResponse in app/schemas/imaging_study.py
const LINK = {
  id: 11,
  imaging_study_id: 3,
  entity_id: 8,
  relevance_note: 'follow-up',
  entity_name: 'Lung nodule',
  entity_date: '2026-01-02',
  entity_status: 'active',
  imaging_study_name: 'CT CHEST',
  imaging_study_date: '2026-02-01',
};

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset().mockResolvedValue([]));
});

const renderCard = (props: Parameters<typeof RecordLinkCard>[0]) =>
  render(
    <InlineCreateProvider>
      <RecordLinkCard patientId={7} {...props} />
    </InlineCreateProvider>
  );

describe("RecordLinkCard - a procedure's or condition's imaging studies", () => {
  it.each(['procedures', 'conditions'] as const)(
    'lists the studies linked to the %s record, with "+ Link" but no "+ Add"',
    async recordPath => {
      api.getRecordImagingStudyLinks.mockResolvedValue([LINK]);
      renderCard({ kind: 'imagingStudies', recordPath, recordId: 8 });

      expect(await screen.findByText('CT CHEST')).toBeInTheDocument();
      expect(screen.getByText('follow-up')).toBeInTheDocument();
      expect(api.getRecordImagingStudyLinks).toHaveBeenCalledWith(
        recordPath,
        8,
        expect.anything()
      );
      expect(
        screen
          .getAllByRole('button', { name: 'common:buttons.link' })
          .some(button => !button.hasAttribute('aria-haspopup'))
      ).toBe(true);
      // Studies only come from importing their files
      expect(
        screen.queryByRole('button', { name: /common:inlineCreate\.add/ })
      ).toBeNull();
    }
  );
});

describe("RecordLinkCard - an imaging study's procedures and conditions", () => {
  it.each(['procedures', 'conditions'] as const)(
    "lists the study's own %s links",
    async kind => {
      api.getImagingStudyLinks.mockResolvedValue([LINK]);
      renderCard({ kind, recordPath: 'imaging-studies', recordId: 3 });

      expect(await screen.findByText('Lung nodule')).toBeInTheDocument();
      expect(api.getImagingStudyLinks).toHaveBeenCalledWith(
        3,
        kind,
        expect.anything()
      );
      // A medication's conditions come from another route
      expect(api.getMedicationConditions).not.toHaveBeenCalled();
    }
  );
});
