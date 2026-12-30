import type { ComponentType } from 'react';
import { useTranslation } from 'react-i18next';

import { usePractitioners } from '../../hooks/useGlobalData';
import { apiService } from '../../services/api';
import {
  INITIAL_VISIT_FORM_DATA,
  buildVisitPayload,
  validateVisitForm,
  type VisitFormData,
} from '../../utils/visitFormUtils';
import { applyPrefill } from '../../utils/inlineCreatePrefill';
import type { InlineCreateDialogProps } from '../../contexts/InlineCreateContext';
import MantineVisitForm from '../medical/MantineVisitForm';
import { useInlineCreateFlow } from './useInlineCreateFlow';

// The JS form infers every destructured prop as required; the dialog passes what it needs.
const VisitForm = MantineVisitForm as unknown as ComponentType<
  Record<string, unknown>
>;

/** Add Visit, opened from inside another dialog (see InlineCreateContext). */
const VisitCreateDialog = (props: InlineCreateDialogProps) => {
  const { t } = useTranslation(['common']);
  const { practitioners } = usePractitioners() as {
    practitioners: unknown[];
  };

  const flow = useInlineCreateFlow<VisitFormData>({
    ...props,
    entity: 'visit',
    initialData: applyPrefill('visits', INITIAL_VISIT_FORM_DATA, props.prefill),
    validate: validateVisitForm,
    buildPayload: buildVisitPayload,
    create: payload => apiService.createEncounter(payload),
  });

  return (
    <VisitForm
      isOpen
      onClose={flow.close}
      title={t('common:inlineCreate.add.visit', 'Add Visit')}
      formData={flow.formData}
      onInputChange={flow.handleInputChange}
      onSubmit={flow.handleSubmit}
      practitioners={practitioners}
      editingVisit={null}
      isLoading={flow.busy}
      formError={flow.error}
      patientId={props.patientId}
      onDocumentManagerRef={flow.setDocumentManager}
    />
  );
};

export default VisitCreateDialog;
