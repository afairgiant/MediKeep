import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  getStudyTitle,
  type StudyTitleSource,
} from '../../../constants/imagingConstants';
import type { ImagingStudy } from '../../../types/imaging';

/**
 * Names imported studies from the page's list. The last copy seen of each is kept, so a
 * study that leaves the list, such as one moved to another patient, keeps its name.
 */
export const useStudyTitles = (studyIds: number[], studies: ImagingStudy[]) => {
  const { t } = useTranslation(['imaging', 'shared']);
  const [sources, setSources] = useState<Record<number, StudyTitleSource>>({});
  // A new array each render; its contents are what matter
  const idsKey = studyIds.join(',');
  const listed = useMemo(
    () => new Map(studies.map(study => [study.id, study])),
    [studies]
  );

  useEffect(() => {
    if (!idsKey) return;
    const ids = idsKey.split(',').map(Number);
    setSources(prev => {
      const next = { ...prev };
      let changed = false;
      ids.forEach(id => {
        const study = listed.get(id);
        if (study && next[id] !== study) {
          next[id] = study;
          changed = true;
        }
      });
      return changed ? next : prev;
    });
  }, [idsKey, listed]);

  const studyTitle = useCallback(
    (studyId: number) => {
      // The page's copy is the newest; the kept one covers a study no longer listed
      const source = listed.get(studyId) ?? sources[studyId];
      return source
        ? getStudyTitle(source, t)
        : t('untitled', 'Untitled study');
    },
    [listed, sources, t]
  );

  const clear = useCallback(() => setSources({}), []);

  return { studyTitle, clear };
};
