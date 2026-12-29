# Translation Usage Guide

This guide shows how to use the i18next localization framework in MediKeep components.

## Table of Contents
- [Quick Start](#quick-start)
- [Using Translations in Components](#using-translations-in-components)
- [Translation Key Structure](#translation-key-structure)
- [Common Patterns](#common-patterns)
- [Medical Form Examples](#medical-form-examples)
- [Error Message Examples](#error-message-examples)
- [Best Practices](#best-practices)

---

## Quick Start

### Basic Usage

```jsx
import { useTranslation } from 'react-i18next';

function MyComponent() {
  const { t } = useTranslation();

  return (
    <button>{t('common:buttons.save')}</button>
  );
}
```

### Using Custom Hook

```jsx
import useTranslations from '../i18n/useTranslations';

function MyComponent() {
  const { t } = useTranslations('common');  // Set default namespace

  return (
    <button>{t('buttons.save')}</button>  // No need to prefix with namespace
  );
}
```

---

## Using Translations in Components

### 1. Simple Button Labels

**Before:**
```jsx
<Button>Save</Button>
<Button>Cancel</Button>
<Button>Delete</Button>
```

**After:**
```jsx
import { useTranslation } from 'react-i18next';

function MyForm() {
  const { t } = useTranslation('common');

  return (
    <>
      <Button>{t('buttons.save')}</Button>
      <Button>{t('buttons.cancel')}</Button>
      <Button>{t('buttons.delete')}</Button>
    </>
  );
}
```

### 2. Form Field Labels

**Before:**
```jsx
<TextInput
  label="Full Name"
  placeholder="Enter your name"
  description="Your legal name as it appears on official documents"
/>
```

**After:**
```jsx
import { useTranslation } from 'react-i18next';

function NameField() {
  const { t } = useTranslation('medical');

  return (
    <TextInput
      label={t('common.fields.fullName.label')}
      placeholder={t('common.fields.fullName.placeholder')}
      description={t('common.fields.fullName.description')}
    />
  );
}
```

### 3. Loading & Empty States

**Before:**
```jsx
if (loading) return <div>Loading...</div>;
if (!data?.length) return <div>No data available</div>;
```

**After:**
```jsx
import { useTranslation } from 'react-i18next';

function DataList() {
  const { t } = useTranslation('common');

  if (loading) return <div>{t('labels.loading')}</div>;
  if (!data?.length) return <div>{t('labels.noData')}</div>;

  return <div>{/* render data */}</div>;
}
```

### 4. Error Messages

**Before:**
```jsx
if (error) {
  showNotification({
    title: 'Error',
    message: 'Failed to upload file. Please try again.',
    color: 'red',
  });
}
```

**After:**
```jsx
import { useTranslation } from 'react-i18next';

function FileUploader() {
  const { t } = useTranslation('errors');

  if (error) {
    showNotification({
      title: t('general.unknownError'),
      message: t('upload.failed'),
      color: 'red',
    });
  }
}
```

### 5. Auth and Account-Security Error Codes

Auth failures carry an `error_code` from `app/core/http/auth_codes.py`. The client renders `auth:errors.<error_code>` and falls back to the server's message for a code it has no key for:

```tsx
import { authErrorCopy, authErrorText } from '../../utils/authErrorCopy';

const { t: tAuth } = useTranslation('auth');

// From a simpleAuthService result ({ error, errorCode })
authErrorCopy(tAuth, result.errorCode, result.error);

// From an error thrown by apiService, which carries errorCode
authErrorText(tAuth, caughtError, t('security.twoFactor.failed'));

// A refusal that leaves one try: auth:lastAttempt.wait or .signInAgain, else null
lastAttemptWarning(tAuth, result.data /* or caughtError.data */);
```

A new `AuthErrorCode` needs an `auth:errors` key in all 13 locales. Two-factor sign-in copy is under `auth:login.twoFactor.*`; the Settings copy is under `settings:security.twoFactor.*`, `settings:security.trustedDevices.*` and `settings:security.sessions.*`, and its toasts under `notifications:toasts.security.*`. Browser names built from a user agent ("Firefox on Windows") use `common:device.*` through the `useDeviceName` hook.

The admin side lives in the `admin` namespace: audit-log action names under `auditLog.actions.<action>` (one per `ActionType`), failed sign-in reasons under `auditLog.failureReasons.<reason>`, and the User Management two-factor column, menu items and reset dialog under `users.twoFactor.*`, `users.resetTwoFactor`, `users.clearLockout` and `users.resetTwoFactorModal.*`. A new `ActionType` or `LoginFailureReason` needs its key in all 13 locales; the components fall back to the raw value. Security notification events need `notifications:events.<event_type>.name` and `.description`.

---

## Translation Key Structure

### Available Namespaces

- **admin** - Admin dashboard, backup management, system health
- **auth** - Login, registration, SSO
- **common** - Buttons, labels, messages, time, pagination
- **documents** - Document manager, uploads, Paperless integration
- **errors** - Error, success, and warning messages
- **imaging** - Imaging Studies page, view and edit forms, the viewer (`imaging:viewer.*`), and the dialog that turns an attachment into a study (`imaging:convert.*`), and the window that finds imaging files among a patient's attachments and imports several at once (`imaging:scan.*`). `imaging:modalities.*` names DICOM modality codes (`CT`, `MR`, ...); a code without an entry is shown as-is, so add new codes here rather than in code
- **invitations** - Patient sharing invitations
- **labresults** - Lab result forms, tables, trends
- **medical** - All medical form fields (14 forms)
- **navigation** - Menu items, page titles, sections
- **notifications** - Toasts, notification channels and events
- **reportPdf** - Generated PDF report text (sections: `categories`, `fields`, `insuranceDetails`, `relationships`, `values`, `report`). Stored enum values (status, severity, type, ...) are translated at render time with `ReportTranslator.value()` from the `values` section; unknown or free-text values are printed unchanged.
- **reports** - Custom report builder, export page
- **settings** - User, notification, and Paperless settings
- **shared** - Field and label definitions reused across namespaces. `shared:notesEditor.*` holds the Markdown notes editor's toolbar, preview and help text, plus the placeholder words it inserts (`boldPlaceholder`, `italicPlaceholder`, `linkPlaceholder`); Markdown syntax itself is never translated
- **vitals** - Vitals forms, stats, trends

Check **shared** before adding a label or field name; most common ones already
live there and are translated in all 13 locales.

### Key Naming Convention

Format: `namespace:category.subcategory.field`

Examples:
- `common:buttons.save`
- `medical:allergies.allergen.label`
- `errors:upload.failed`
- `navigation:menu.dashboard`

---

## Common Patterns

### Pattern 1: Using Shared Field Definitions

Many fields (like notes, tags, status) are defined in `medical:common.fields`:

```jsx
import { useTranslation } from 'react-i18next';

function NotesField() {
  const { t } = useTranslation('medical');

  return (
    <Textarea
      label={t('common.fields.notes.label')}
      placeholder={t('common.fields.notes.placeholder')}
      description={t('common.fields.notes.description')}
    />
  );
}
```

### Pattern 2: Using Shared Status Options

Status options are shared across many forms:

```jsx
import { useTranslation } from 'react-i18next';

function StatusSelect() {
  const { t } = useTranslation('medical');

  const statusOptions = [
    { value: 'active', label: t('common.status.active') },
    { value: 'inactive', label: t('common.status.inactive') },
    { value: 'resolved', label: t('common.status.resolved') },
  ];

  return <Select data={statusOptions} label={t('common.fields.status.label')} />;
}
```

### Pattern 3: Using Shared Severity Levels

Severity options are shared across allergies, conditions, symptoms, etc.:

```jsx
import { useTranslation } from 'react-i18next';

function SeveritySelect() {
  const { t } = useTranslation('medical');

  const severityOptions = [
    { value: 'mild', label: t('common.severity.mild') },
    { value: 'moderate', label: t('common.severity.moderate') },
    { value: 'severe', label: t('common.severity.severe') },
    { value: 'lifeThreatening', label: t('common.severity.lifeThreatening') },
  ];

  return <Select data={severityOptions} label={t('common.fields.severity.label')} />;
}
```

---

## Medical Form Examples

### Example 1: Allergy Form

```jsx
import { useTranslation } from 'react-i18next';

function AllergyForm() {
  const { t } = useTranslation('medical');

  return (
    <form>
      <TextInput
        label={t('allergies.allergen.label')}
        placeholder={t('allergies.allergen.placeholder')}
        description={t('allergies.allergen.description')}
        required
      />

      <Select
        label={t('allergies.severity.label')}
        placeholder={t('allergies.severity.placeholder')}
        description={t('allergies.severity.description')}
        data={[
          { value: 'mild', label: t('allergies.severity.options.mild') },
          { value: 'moderate', label: t('allergies.severity.options.moderate') },
          { value: 'severe', label: t('allergies.severity.options.severe') },
          { value: 'lifeThreatening', label: t('allergies.severity.options.lifeThreatening') },
        ]}
      />

      <TextInput
        label={t('allergies.reaction.label')}
        placeholder={t('allergies.reaction.placeholder')}
        description={t('allergies.reaction.description')}
      />

      <Textarea
        label={t('common.fields.notes.label')}
        placeholder={t('allergies.notes.placeholder')}
        description={t('allergies.notes.description')}
      />
    </form>
  );
}
```

### Example 2: Medication Form

```jsx
import { useTranslation } from 'react-i18next';

function MedicationForm() {
  const { t } = useTranslation('medical');

  return (
    <form>
      <TextInput
        label={t('medications.medicationName.label')}
        placeholder={t('medications.medicationName.placeholder')}
        description={t('medications.medicationName.description')}
        required
      />

      <TextInput
        label={t('medications.dosage.label')}
        placeholder={t('medications.dosage.placeholder')}
        description={t('medications.dosage.description')}
      />

      <Select
        label={t('medications.route.label')}
        placeholder={t('medications.route.placeholder')}
        description={t('medications.route.description')}
        data={[
          { value: 'oral', label: t('medications.route.options.oral') },
          { value: 'injection', label: t('medications.route.options.injection') },
          { value: 'topical', label: t('medications.route.options.topical') },
          // ... other routes
        ]}
      />

      <DatePicker
        label={t('common.fields.startDate.label')}
        placeholder={t('common.fields.startDate.placeholder')}
        description={t('common.fields.startDate.description')}
      />
    </form>
  );
}
```

---

## Error Message Examples

### Example 1: File Upload Errors

```jsx
import { useTranslation } from 'react-i18next';

function FileUploader() {
  const { t } = useTranslation('errors');

  const handleUpload = async (file) => {
    try {
      await uploadFile(file);
      showNotification({
        title: t('success.uploadSuccess'),
        color: 'green',
      });
    } catch (error) {
      let errorMessage = t('upload.failed');

      if (error.message.includes('size')) {
        errorMessage = t('upload.fileTooLarge');
      } else if (error.message.includes('type')) {
        errorMessage = t('upload.invalidFileType');
      } else if (error.message.includes('network')) {
        errorMessage = t('network.unavailable');
      }

      showNotification({
        title: t('general.unknownError'),
        message: errorMessage,
        color: 'red',
      });
    }
  };
}
```

### Example 2: Form Validation

```jsx
import { useTranslation } from 'react-i18next';

function validateForm(values) {
  const { t } = useTranslation('errors');
  const errors = {};

  if (!values.email) {
    errors.email = t('form.requiredFieldMissing');
  } else if (!/^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$/i.test(values.email)) {
    errors.email = t('form.invalidEmail');
  }

  if (!values.phone) {
    errors.phone = t('form.requiredFieldMissing');
  } else if (!/^\d{10}$/.test(values.phone.replace(/\D/g, ''))) {
    errors.phone = t('form.invalidPhone');
  }

  return errors;
}
```

---

## Best Practices

### 1. Always Use Namespaces

✅ **Good:**
```jsx
const { t } = useTranslation('medical');
// ...
label={t('allergies.allergen.label')}
```

❌ **Bad:**
```jsx
const { t } = useTranslation();
// ...
label={t('medical:allergies.allergen.label')}  // Harder to read
```

### 2. Extract to Constants for Repeated Options

✅ **Good:**
```jsx
const STATUS_OPTIONS = useMemo(() => [
  { value: 'active', label: t('common.status.active') },
  { value: 'inactive', label: t('common.status.inactive') },
], [t]);
```

### 3. Use Shared Fields When Available

✅ **Good:**
```jsx
// Use shared field definition
label={t('common.fields.notes.label')}
placeholder={t('common.fields.notes.placeholder')}
```

❌ **Bad:**
```jsx
// Don't duplicate what's already in common
label={t('allergies.notes.label')}  // If this is just "Notes", use common!
```

### 4. Keep Translation Keys Close to Usage

✅ **Good:**
```jsx
function AllergyCard({ allergy }) {
  const { t } = useTranslation('medical');
  // Translation keys used immediately
}
```

### 5. Verify Keys Exist Before You Ship Them

`fallbackLng` is `en`, so a key missing from `public/locales/en` has nothing to
fall back to and i18next renders the raw key into the UI.

Adding a language to the UI: add it to `SUPPORTED_LANGUAGES` in
`app/schemas/user_preferences.py` (also drives PDF reports) and to
`frontend/src/constants/languages.ts`; `tests/test_supported_languages_sync.py`
fails if they differ. A locale directory may exist before it is listed.
Languages needing a non-Latin PDF font also need an entry in `app/services/report_fonts.py`
and a font package in `docker/Dockerfile`.

```bash
npm run i18n:check     # parity of the other 12 locales against English
node scripts/check-exposed-keys.js --locale en   # keys used in code but absent from English
```

The two checks cover different gaps: `i18n:check` compares locales to English and
cannot see a key that English itself is missing. `check-exposed-keys` reads the
source, resolves each key's namespace, and reports the ones that would surface as
raw strings. It runs in CI via `src/__tests__/localization/exposedKeys.test.js`.

---

## Quick Reference

### Common Buttons
```jsx
t('shared:labels.save')
t('shared:fields.cancel')
t('shared:buttons.delete')
t('shared:buttons.edit')
t('common:buttons.addNew')
t('common:buttons.create')
```

### Common Labels
```jsx
t('common:labels.loading')
t('shared:labels.actions')
t('shared:labels.category')
t('shared:labels.active')
t('common:filters.defaults.status.inactive')
```

### Common Messages
```jsx
t('shared:labels.success')
t('shared:labels.error')
t('common:messages.updateSuccess')
t('common:labels.pleaseTryAgain')
```

### Shared Fields
```jsx
t('shared:fields.additionalNotes')
t('shared:fields.status')
t('shared:fields.severity')
t('shared:fields.onsetDate')
t('shared:labels.name')
t('shared:labels.description')
```

### Navigation
```jsx
t('shared:labels.dashboard')
t('navigation:menu.patients')
t('shared:labels.medicalRecords')
t('shared:labels.settings')
```

---

## New Features - PR #350 Examples

### Modal Dialog Translations

#### Linking Medications to Conditions

```jsx
import { useTranslation } from 'react-i18next';
import { Modal, Button } from '@mantine/core';

function ConditionRelationships() {
  const { t } = useTranslation('common');

  return (
    <>
      <Button onClick={openModal}>
        {t('buttons.linkMedication')}
      </Button>

      <Modal
        opened={opened}
        onClose={close}
        title={t('modals.linkMedicationToCondition')}
      >
        <Select
          label={t('modals.selectMedication')}
          placeholder={t('modals.chooseMedicationToLink')}
          data={medications}
        />
        <Textarea
          label={t('modals.relevanceNoteOptional')}
          placeholder={t('modals.relevanceNote')}
        />
      </Modal>
    </>
  );
}
```

#### Linking Conditions to Lab Results

```jsx
import { useTranslation } from 'react-i18next';

function LabResultRelationships() {
  const { t } = useTranslation(['common', 'medical']);

  return (
    <>
      <Button>{t('common:buttons.linkCondition')}</Button>

      <Modal title={t('common:modals.linkConditionToLabResult')}>
        <Text>{t('common:modals.chooseConditionToLink')}</Text>
        <Text>{t('labresults:form.linkConditionsDescription')}</Text>
      </Modal>
    </>
  );
}
```

### Patient Form Translations

```jsx
import { useTranslation } from 'react-i18next';

function MantinePatientForm({ isEditing }) {
  const { t } = useTranslation('common');

  return (
    <form>
      <Title>
        {isEditing
          ? t('patients.form.editTitle')
          : t('patients.form.createTitle')}
      </Title>

      {/* Sections */}
      <Divider label={t('patients.form.sections.basicInformation')} />
      <Divider label={t('patients.form.sections.medicalInformation')} />
      <Divider label={t('patients.form.sections.contactInformation')} />

      {/* Fields */}
      <TextInput
        label={t('patients.form.firstName.label')}
        placeholder={t('patients.form.firstName.placeholder')}
        description={t('patients.form.firstName.description')}
      />

      <Select
        label={t('patients.form.gender.label')}
        placeholder={t('patients.form.gender.placeholder')}
        data={[
          { value: 'male', label: t('patients.form.gender.options.male') },
          { value: 'female', label: t('patients.form.gender.options.female') },
          { value: 'other', label: t('patients.form.gender.options.other') },
        ]}
      />

      <Select
        label={t('patients.form.relationship.label')}
        placeholder={t('patients.form.relationship.placeholder')}
        data={[
          { value: 'self', label: t('patients.form.relationship.options.self') },
          { value: 'spouse', label: t('patients.form.relationship.options.spouse') },
          { value: 'child', label: t('patients.form.relationship.options.child') },
        ]}
      />

      {/* Buttons */}
      <Button loading={isSubmitting}>
        {isSubmitting
          ? t('patients.form.buttons.saving')
          : isEditing
          ? t('patients.form.buttons.updatePatient')
          : t('patients.form.buttons.createPatient')}
      </Button>
    </form>
  );
}
```

### Symptom Episode Management

```jsx
import { useTranslation } from 'react-i18next';

function SymptomsPage() {
  const { t } = useTranslation('common');

  return (
    <>
      <Title>{t('symptoms.title')}</Title>

      <Button onClick={openAddModal}>
        {t('symptoms.addSymptom')}
      </Button>

      <Button onClick={openLogModal}>
        {t('symptoms.logEpisode')}
      </Button>

      {/* Add Symptom Modal */}
      <Modal
        opened={addModalOpened}
        title={t('symptoms.addSymptomTitle')}
      >
        {/* Form fields */}
      </Modal>

      {/* Log Episode Modal */}
      <Modal
        opened={logModalOpened}
        title={t('symptoms.logEpisodeTitle')}
      >
        <Textarea
          label={t('symptoms.occurrence.additionalNotes.label')}
          placeholder={t('symptoms.occurrence.additionalNotes.placeholder')}
          description={t('symptoms.occurrence.additionalNotes.description')}
        />
      </Modal>

      {/* Edit Episode Modal */}
      <Modal
        opened={editModalOpened}
        title={t('symptoms.editEpisodeTitle')}
      >
        {/* Form fields */}
      </Modal>
    </>
  );
}
```

### Lab Results Enhanced Options

```jsx
import { useTranslation } from 'react-i18next';

function LabResultForm() {
  const { t } = useTranslation('labresults');

  return (
    <>
      <Select
        label={t('testStatus.label')}
        data={[
          { value: 'ordered', label: t('status.ordered') },
          { value: 'inProgress', label: t('status.inProgress') },
          { value: 'completed', label: t('status.completed') },
          { value: 'cancelled', label: t('status.cancelled') },
        ]}
      />

      <Select
        label={t('testCategory.label')}
        data={[
          { value: 'bloodWork', label: t('category.bloodWork') },
          { value: 'imaging', label: t('category.imaging') },
          { value: 'pathology', label: t('category.pathology') },
        ]}
      />

      <Select
        label={t('labResult.label')}
        data={[
          { value: 'normal', label: t('result.normal') },
          { value: 'abnormal', label: t('result.abnormal') },
          { value: 'critical', label: t('result.critical') },
        ]}
      />

      {/* Related Conditions Section */}
      <Divider label={t('form.linkConditionsTitle')} />
      <Text>{t('labresults:form.linkConditionsDescription')}</Text>
    </>
  );
}
```

### Immunization Site, Route, and Manufacturer Options

```jsx
import { useTranslation } from 'react-i18next';

function ImmunizationForm() {
  const { t } = useTranslation('medical');

  return (
    <>
      <Select
        label={t('immunizations.site.label')}
        data={[
          { value: 'leftDeltoid', label: t('immunizations.siteOptions.leftDeltoid') },
          { value: 'rightDeltoid', label: t('immunizations.siteOptions.rightDeltoid') },
          { value: 'leftThigh', label: t('immunizations.siteOptions.leftThigh') },
          { value: 'rightThigh', label: t('immunizations.siteOptions.rightThigh') },
        ]}
      />

      <Select
        label={t('immunizations.route.label')}
        data={[
          { value: 'intramuscular', label: t('immunizations.routeOptions.intramuscular') },
          { value: 'subcutaneous', label: t('immunizations.routeOptions.subcutaneous') },
          { value: 'intradermal', label: t('immunizations.routeOptions.intradermal') },
        ]}
      />

      <Select
        label={t('immunizations.manufacturer.label')}
        data={[
          { value: 'pfizer', label: t('immunizations.manufacturerOptions.pfizer') },
          { value: 'moderna', label: t('immunizations.manufacturerOptions.moderna') },
          { value: 'jj', label: t('immunizations.manufacturerOptions.jj') },
        ]}
      />
    </>
  );
}
```

### Search Placeholders for Medical Pages

```jsx
import { useTranslation } from 'react-i18next';

function MedicationsPage() {
  const { t } = useTranslation('common');

  return (
    <TextInput
      placeholder={t('searchPlaceholders.medications')}
      // Shows: "Search medications, indications, dosages, tags..."
    />
  );
}

function LabResultsPage() {
  const { t } = useTranslation('common');

  return (
    <TextInput
      placeholder={t('searchPlaceholders.labResults')}
      // Shows: "Search lab results, test codes, facilities, practitioners, tags..."
    />
  );
}
```

### Relationship Error Messages

```jsx
import { useTranslation } from 'react-i18next';
import { notifications } from '@mantine/notifications';

function handleAddMedication() {
  const { t } = useTranslation('errors');

  try {
    await api.addMedicationRelationship(data);
  } catch (error) {
    notifications.show({
      title: t('patientForm.error'),
      message: t('relationships.addMedicationFailed'),
      color: 'red',
    });
  }
}

function handleAddCondition() {
  const { t } = useTranslation('errors');

  try {
    await api.addConditionRelationship(data);
  } catch (error) {
    notifications.show({
      title: t('patientForm.error'),
      message: t('relationships.addConditionFailed'),
      color: 'red',
    });
  }
}
```

### Medication Tabs

```jsx
import { useTranslation } from 'react-i18next';
import { Tabs } from '@mantine/core';

function MedicationDetails() {
  const { t } = useTranslation('medical');

  return (
    <Tabs>
      <Tabs.List>
        <Tabs.Tab value="basic">{t('medications.tabs.basicInfo')}</Tabs.Tab>
        <Tabs.Tab value="details">{t('medications.tabs.details')}</Tabs.Tab>
        <Tabs.Tab value="documents">{t('medications.tabs.documents')}</Tabs.Tab>
        <Tabs.Tab value="notes">{t('medications.tabs.notes')}</Tabs.Tab>
      </Tabs.List>
    </Tabs>
  );
}
```

### Treatment Frequency Options

```jsx
import { useTranslation } from 'react-i18next';

function TreatmentForm() {
  const { t } = useTranslation('medical');

  return (
    <>
      <Select
        label={t('treatments.frequency.label')}
        placeholder={t('treatments.frequency.placeholder')}
        description={t('treatments.frequency.description')}
        data={[
          { value: 'onceDaily', label: t('treatments.frequencyOptions.onceDaily') },
          { value: 'twiceDaily', label: t('treatments.frequencyOptions.twiceDaily') },
          { value: 'weekly', label: t('treatments.frequencyOptions.weekly') },
        ]}
      />

      <DateInput
        label={t('treatments.startDate.label')}
        placeholder={t('treatments.startDate.placeholder')}
        description={t('treatments.startDate.description')}
      />

      <DateInput
        label={t('treatments.endDate.label')}
        placeholder={t('treatments.endDate.placeholder')}
        description={t('treatments.endDate.description')}
      />

      <Select
        label={t('treatments.performingPractitioner.label')}
        placeholder={t('treatments.performingPractitioner.placeholder')}
        description={t('treatments.performingPractitioner.description')}
      />
    </>
  );
}
```

### Vitals Recording with Glucose Context

```jsx
import { useTranslation } from 'react-i18next';

function VitalsForm() {
  const { t } = useTranslation('medical');

  return (
    <>
      <NumberInput
        label={t('vitals.bloodGlucose.label')}
        placeholder={t('vitals.bloodGlucose.placeholder')}
        description={t('vitals.bloodGlucose.description')}
      />

      <Select
        label={t('vitals.modal.glucoseContext')}
        placeholder={t('vitals.modal.glucoseContextPlaceholder')}
        data={[
          { value: 'fasting', label: t('vitals.glucoseContext.fasting') },
          { value: 'before_meal', label: t('vitals.glucoseContext.before_meal') },
          { value: 'after_meal', label: t('vitals.glucoseContext.after_meal') },
          { value: 'random', label: t('vitals.glucoseContext.random') },
        ]}
      />

      <NumberInput
        label={t('vitals.heartRate.label')}
        placeholder={t('vitals.heartRate.placeholder')}
        description={t('vitals.heartRate.description')}
      />

      <NumberInput
        label={t('vitals.temperature.label')}
        placeholder={t('vitals.temperature.placeholder')}
        description={t('vitals.temperature.description')}
      />

      <Textarea
        label={t('common.fields.notes.label')}
        placeholder={t('common.fields.notes.placeholder')}
      />
    </>
  );
}
```

### Glucose Context Filtering in Trends

```jsx
import { useTranslation } from 'react-i18next';

function VitalsTrendChart() {
  const { t } = useTranslation('medical');

  return (
    <>
      <Label>{t('vitals.trends.glucoseContextFilter')}</Label>
      <Select
        placeholder={t('vitals.trends.allContexts')}
        data={[
          { value: null, label: t('vitals.trends.allContexts') },
          { value: 'fasting', label: t('vitals.glucoseContext.fasting') },
          { value: 'before_meal', label: t('vitals.glucoseContext.before_meal') },
          { value: 'after_meal', label: t('vitals.glucoseContext.after_meal') },
          { value: 'random', label: t('vitals.glucoseContext.random') },
        ]}
      />
    </>
  );
}
```

---

## Testing Your Translations

### 1. Check for Missing Keys

Open browser console in development. i18next will log warnings for missing keys.

### 2. Test with Different Languages

Switch between supported languages to verify all translations display correctly:

```jsx
import { useTranslation } from 'react-i18next';

function LanguageSwitcher() {
  const { i18n } = useTranslation();

  return (
    <Select
      value={i18n.language}
      onChange={(value) => i18n.changeLanguage(value)}
      data={[
        { value: 'en', label: 'English' },
        { value: 'de', label: 'Deutsch' },
        { value: 'fr', label: 'Français' },
      ]}
    />
  );
}
```

### 3. Verify Build

```bash
npm run build
# Should build successfully with no translation errors
```

### 4. Run Translation Tests

```bash
# Run translation validation tests
npm test translationKeys.test.js

# Run component translation tests
npm test -- --grep "translations"
```

### 5. Translation Consistency Check (blocking in CI)

```bash
npm run i18n:check                                    # all locales and namespaces
node scripts/check-translations.js --locale de --ns common
node scripts/check-translations.js --suggest-allowlist
```

The check compares every locale in `public/locales` with English and fails on:

- **Repeated keys** within one object, in any locale including English. JSON parsers keep only the last copy, so the earlier text is silently dropped.
- **Missing keys.** Plural keys (`_one`, `_other`) are only required where the locale uses that form, so Thai and Chinese need `_other` only.
- **Extra keys** that English does not have. Plural forms valid for the locale (for example Polish and Russian `_few` and `_many`) are allowed.
- **Empty values.**
- **Placeholder problems:** a `{{placeholder}}` English does not have, or unbalanced braces such as `{{type}`. Dropping a placeholder is rejected by default. The only exceptions are `{{verb}}` (an English grammar slot), which may be dropped on any key, and `{{count}}`, which may be dropped only on the singular plural forms `_one`, `_zero` and `_two` (for example "one file" instead of "{{count}} file").
- **Values identical to English.** URLs, emails, acronyms and single technical tokens are exempt automatically. Anything else must either be translated or be listed in `frontend/scripts/i18n-identical-allowlist.json`, keyed by locale (`"*"` applies to every locale). Only add a value after confirming the English word is correct in that language, for example "Status" in German.

`npm run i18n:fix` copies missing keys from English as placeholders. Those copies fail the identical-to-English check until they are translated, so replace them before committing.

The rules live in `frontend/scripts/lib/i18nCheck.js` with tests in `frontend/scripts/__tests__/`. Only `_one` and `_other` are required for plural forms; `_few` and `_many` for Polish and Russian are not yet enforced.

---

## Need Help?

- **Missing a translation key?** Check the JSON files in `frontend/public/locales/en/`
- **Adding new translations?** Follow the existing structure and naming conventions
- **Translation not showing?** Check console for missing key warnings
- **Want to add a new language?** See [docs/LOCALIZATION_GUIDE.md](./LOCALIZATION_GUIDE.md)

For more details, see:
- [docs/LOCALIZATION_GUIDE.md](./LOCALIZATION_GUIDE.md) - How to add new languages
- [docs/LOCALIZATION_SUMMARY.md](./LOCALIZATION_SUMMARY.md) - Framework overview
- [docs/working_docs/LOCALIZATION_IMPLEMENTATION.md](./working_docs/LOCALIZATION_IMPLEMENTATION.md) - Implementation tracking
