import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { apiService } from '../../../services/api';
import logger from '../../../services/logger';
import { notifyError } from '../../../utils/notifyTranslated';
import type {
  ImagingImportSummary,
  ImagingStudy,
  ImagingStudyFormData,
} from '../../../types/imaging';

/** The editable study fields as the API takes them; cleared fields are null. */
export interface ImagingStudyUpdate {
  title: string | null;
  notes: string | null;
  report_text: string | null;
  practitioner_id: number | null;
  tags: string[];
}

interface EditorOptions {
  /** Saves the update; a falsy result means it failed and the form stays open. */
  save: (_studyId: number, _update: ImagingStudyUpdate) => Promise<unknown>;
  /** Runs when a study opens, and when a save for a study no longer open fails. */
  clearError: () => void;
}

const api = apiService as unknown as {
  getImagingStudy: (_studyId: number) => Promise<ImagingStudy>;
};

const EMPTY_FORM_DATA: ImagingStudyFormData = {
  title: '',
  notes: '',
  report_text: '',
  practitioner_id: '',
  tags: [],
};

const toId = (value: string): number | null => (value ? Number(value) : null);
const toText = (value: string): string | null => (value.trim() ? value : null);
const toFormId = (value: number | null): string =>
  value === null ? '' : String(value);

/** The one study an import created, unless it may belong to another patient. */
export const studyToEditAfterImport = (
  summary: ImagingImportSummary
): number | null => {
  const created = summary.studies.filter(result => result.created);
  if (created.length !== 1 || created[0].patient_mismatch) return null;
  return created[0].study_id;
};

/**
 * Calls edit with the study a finished import created, once per import, and only
 * when the import's dialog is open as it finishes.
 */
export const useEditAfterImport = (
  jobId: string | undefined,
  summary: ImagingImportSummary | null | undefined,
  isOpen: boolean,
  edit: (_studyId: number) => void
) => {
  const handledRef = useRef<string | null>(null);

  useEffect(() => {
    if (!jobId || !summary || handledRef.current === jobId) return;
    handledRef.current = jobId;
    const studyId = studyToEditAfterImport(summary);
    if (isOpen && studyId !== null) edit(studyId);
  }, [jobId, summary, isOpen, edit]);
};

/** Form state for editing one imaging study, opened from a study or by its id. */
export const useImagingStudyEditor = ({ save, clearError }: EditorOptions) => {
  const [editingStudy, setEditingStudy] = useState<ImagingStudy | null>(null);
  const [formData, setFormData] =
    useState<ImagingStudyFormData>(EMPTY_FORM_DATA);
  const [loadingId, setLoadingId] = useState<number | null>(null);
  const editingRef = useRef<ImagingStudy | null>(null);
  // Each open or close replaces any study still loading
  const requestRef = useRef(0);

  useEffect(() => {
    editingRef.current = editingStudy;
  }, [editingStudy]);

  useEffect(
    () => () => {
      requestRef.current += 1;
    },
    []
  );

  const open = useCallback(
    (study: ImagingStudy) => {
      requestRef.current += 1;
      setLoadingId(null);
      setEditingStudy(study);
      setFormData({
        title: study.title ?? '',
        notes: study.notes ?? '',
        report_text: study.report_text ?? '',
        practitioner_id: toFormId(study.practitioner_id),
        tags: study.tags ?? [],
      });
      clearError();
    },
    [clearError]
  );

  const openById = useCallback(
    async (studyId: number) => {
      requestRef.current += 1;
      const request = requestRef.current;
      setLoadingId(studyId);
      try {
        const study = await api.getImagingStudy(studyId);
        if (requestRef.current === request) open(study);
      } catch (error) {
        if (requestRef.current !== request) return;
        setLoadingId(null);
        logger.error('imaging_study_load_error', {
          message: 'Failed to load an imaging study for editing',
          status: (error as { status?: number })?.status,
          component: 'useImagingStudyEditor',
        });
        notifyError('imaging:form.loadFailed', {
          title: 'imaging:form.title',
        });
      }
    },
    [open]
  );

  const close = useCallback(() => {
    requestRef.current += 1;
    setLoadingId(null);
    setEditingStudy(null);
  }, []);

  const handleFieldChange = useCallback(
    <K extends keyof ImagingStudyFormData>(
      name: K,
      value: ImagingStudyFormData[K]
    ) => setFormData(prev => ({ ...prev, [name]: value })),
    []
  );

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editingStudy) return;
    const submitted = editingStudy;

    // Cleared fields are sent as null; the API leaves out-of-payload fields unchanged
    const success = await save(submitted.id, {
      title: toText(formData.title),
      notes: toText(formData.notes),
      report_text: toText(formData.report_text),
      practitioner_id: toId(formData.practitioner_id),
      tags: formData.tags,
    });

    // The form may have been closed and another study opened while this saved
    if (editingRef.current !== submitted) {
      if (!success) clearError();
      return;
    }
    if (success) {
      setEditingStudy(null);
    }
  };

  return {
    editingStudy,
    formData,
    loadingId,
    open,
    openById,
    close,
    handleFieldChange,
    handleSubmit,
  };
};
