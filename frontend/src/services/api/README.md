# API Services Documentation

This directory contains the streamlined API services for the Medical Records application. The API has been optimized into a focused, maintainable structure with comprehensive medical record management capabilities.

## Structure

```
src/services/api/
├── baseApi.js          # Base API service with common functionality and request management
├── adminApi.js         # Admin-specific API calls and management functions
├── index.js            # Main comprehensive API service with all medical endpoints
└── README.md           # This documentation
```

## Base API Service (`baseApi.js`)

Contains common functionality and advanced request management features:

- **Configuration**: Environment-aware API base URL configuration
- **Authentication**: JWT token validation and automatic cleanup
- **Request Management**: Queue-based request handling with concurrency control
- **Error Handling**: Comprehensive error handling and logging
- **Performance**: Request batching and connection management

### Key Features:

- Automatic token validation and expiration checking
- Request queuing to prevent overwhelming the server
- Concurrent request limiting (max 3 simultaneous requests)
- Environment-specific URL handling for development and production
- Advanced error parsing and user-friendly error messages

## Main API Service (`index.js`)

The comprehensive API service that provides all medical record management functionality:

### Authentication & Security

- `login(username, password, signal)` - User authentication with OAuth2 flow
- `register(username, password, email, fullName, signal)` - User registration
- Automatic JWT token validation and expiration handling
- Secure request headers with Bearer token authentication

### Patient Management

- `getCurrentPatient(signal)` - Get current user's patient information
- `createCurrentPatient(patientData, signal)` - Create patient profile
- `updateCurrentPatient(patientData, signal)` - Update patient information
- `getRecentActivity(signal)` - Get recent patient activity

### Medical Records

#### Lab Results

- `getLabResults(signal)` - Get all lab results
- `getPatientLabResults(patientId, signal)` - Get lab results for specific patient
- `getLabResult(labResultId, signal)` - Get single lab result
- `createLabResult(labResultData, signal)` - Create new lab result
- `updateLabResult(labResultId, labResultData, signal)` - Update lab result
- `deleteLabResult(labResultId, signal)` - Delete lab result

#### Lab Result Files

- `getLabResultFiles(labResultId, signal)` - Get files for lab result
- `uploadLabResultFile(labResultId, file, description, signal)` - Upload file
- `downloadLabResultFile(fileId, signal)` - Download file as blob
- `deleteLabResultFile(fileId, signal)` - Delete file

#### Medications

- `getMedications(signal)` - Get all medications
- `getPatientMedications(patientId, signal)` - Get patient medications
- `createMedication(medicationData, signal)` - Create medication (with validation)
- `updateMedication(medicationId, medicationData, signal)` - Update medication
- `deleteMedication(medicationId, signal)` - Delete medication
- `sendMedicationTestReminder(medicationId, signal)` - Fire a one-shot test reminder notification

#### Immunizations

- `getImmunizations(signal)` - Get all immunizations
- `getPatientImmunizations(patientId, signal)` - Get patient immunizations
- `createImmunization(immunizationData, signal)` - Create immunization
- `updateImmunization(immunizationId, immunizationData, signal)` - Update immunization
- `deleteImmunization(immunizationId, signal)` - Delete immunization

#### Allergies

- `getAllergies(signal)` - Get all allergies
- `getPatientAllergies(patientId, signal)` - Get patient allergies
- `getAllergy(allergyId, signal)` - Get single allergy
- `createAllergy(allergyData, signal)` - Create allergy
- `updateAllergy(allergyId, allergyData, signal)` - Update allergy
- `deleteAllergy(allergyId, signal)` - Delete allergy

#### Conditions

- `getConditions(signal)` - Get all conditions
- `getPatientConditions(patientId, signal)` - Get patient conditions
- `getCondition(conditionId, signal)` - Get single condition
- `createCondition(conditionData, signal)` - Create condition
- `updateCondition(conditionId, conditionData, signal)` - Update condition
- `deleteCondition(conditionId, signal)` - Delete condition
- `getConditionMedicationLinks(conditionId, signal)` - Get the medications linked to a condition, with medication details

#### Treatments

- `getTreatments(signal)` - Get all treatments
- `getPatientTreatments(patientId, signal)` - Get patient treatments
- `getTreatment(treatmentId, signal)` - Get single treatment
- `createTreatment(treatmentData, signal)` - Create treatment
- `updateTreatment(treatmentId, treatmentData, signal)` - Update treatment
- `deleteTreatment(treatmentId, signal)` - Delete treatment

#### Procedures

- `getProcedures(signal)` - Get all procedures
- `getPatientProcedures(patientId, signal)` - Get patient procedures
- `getProcedure(procedureId, signal)` - Get single procedure
- `createProcedure(procedureData, signal)` - Create procedure
- `updateProcedure(procedureId, procedureData, signal)` - Update procedure
- `deleteProcedure(procedureId, signal)` - Delete procedure

#### Imaging Studies

Studies are created only by importing DICOM files, so there is no create method.

- `getImagingStudies(signal)` - Get the active patient's imaging studies
- `getPatientImagingStudies(patientId, signal)` - Get a patient's imaging studies
- `getImagingStudy(studyId, signal)` - Get one imaging study
- `getImagingStudySeries(studyId, signal)` - Get a study's series with their instances
- `getImagingInstanceTags(studyId, instanceId, signal)` - Get one image's DICOM header tags as a tree, for the viewer's tag panel
- `getImagingInstanceFileUrl(studyId, instanceId)` - URL of one image's raw DICOM bytes, for the viewer's image loader (authenticated by the session cookie)
- `importImagingFile(file, patientId, { onProgress, signal })` - Upload a `.dcm` or `.zip` as the raw request body (XHR, so `onProgress(loadedBytes, totalBytes)` reports upload progress); retries once on the fallback URL when the first can't be reached; resolves to the queued import job
- `importImagingAttachment(fileId, signal, runId)` - Import a stored `.dcm` or `.zip` attachment into its record's patient (linked to the record when it is a procedure, visit, condition or lab result); resolves to the queued import job. With the `runId` of a run that covers the file, it does not count against the import limit again
- `getImagingAttachmentCandidates(patientId, signal)` - The patient's attachments that look like DICOM files or imaging archives, each with its record and whether a study was already imported from it
- `startImagingAttachmentRun(fileIds, signal)` - Open a run over up to 50 attachments, counted once against the import limit; resolves to `{ run_id }`
- `getImagingImportJob(jobId, signal)` - Get an import job's progress, then its summary or error
- `moveImagingStudy(studyId, targetPatientId, signal)` - Move a study to another patient the user can edit
- `updateImagingStudy(studyId, studyData, signal)` - Update the name, notes, report text, practitioner and tags
- `getImagingStudyLinks(studyId, linkType, signal)`, `createImagingStudyLinksBulk(studyId, linkType, data, signal)`, `updateImagingStudyLink(studyId, linkType, relationshipId, data, signal)`, `deleteImagingStudyLink(studyId, linkType, relationshipId, signal)` - A study's procedure, condition or lab result links (`linkType` is `procedures`, `conditions` or `lab-results`); its visit links use the record-side encounter link helpers with `imaging-studies`
- `getRecordImagingStudyLinks(recordPath, recordId, signal)`, `createRecordImagingStudyLinksBulk(recordPath, recordId, data, signal)`, `updateRecordImagingStudyLink(recordPath, recordId, relationshipId, data, signal)`, `deleteRecordImagingStudyLink(recordPath, recordId, relationshipId, signal)` - The same links from a procedure, condition or lab result (`recordPath` is `procedures`, `conditions` or `lab-results`)
- `deleteImagingStudy(studyId, signal)` - Delete a study; its files move to trash

#### Encounters

- `getEncounters(signal)` - Get all encounters
- `getPatientEncounters(patientId, signal)` - Get patient encounters
- `getEncounter(encounterId, signal)` - Get single encounter
- `createEncounter(encounterData, signal)` - Create encounter
- `updateEncounter(encounterId, encounterData, signal)` - Update encounter
- `deleteEncounter(encounterId, signal)` - Delete encounter
- `sendVisitTestReminder(encounterId, signal)` - Fire a one-shot test visit reminder notification

#### Encounter-Lab Result Relationships

- `getEncounterLabResults(encounterId, signal)` - Get lab results linked to an encounter
- `linkEncounterLabResult(encounterId, data, signal)` - Link a lab result to an encounter
- `linkEncounterLabResultsBulk(encounterId, data, signal)` - Bulk link lab results to an encounter
- `updateEncounterLabResult(encounterId, relationshipId, data, signal)` - Update relationship
- `unlinkEncounterLabResult(encounterId, relationshipId, signal)` - Unlink a lab result from an encounter
- `getLabResultEncounters(labResultId, signal)` - Get encounters linked to a lab result
- `createLabResultEncounter(labResultId, data, signal)` - Link an encounter to a lab result
- `createLabResultEncountersBulk(labResultId, data, signal)` - Bulk link encounters to a lab result
- `updateLabResultEncounter(labResultId, relationshipId, data, signal)` - Update relationship
- `deleteLabResultEncounter(labResultId, relationshipId, signal)` - Unlink an encounter from a lab result

#### Record Lab Result Links

`recordPath` is `medications`, `procedures` or `conditions`.

- `getRecordLabResultLinks(recordPath, recordId, signal)` - Get the lab results linked to a record
- `createRecordLabResultLink(recordPath, recordId, data, signal)` - Link a lab result to a record
- `updateRecordLabResultLink(recordPath, recordId, relationshipId, data, signal)` - Update a link
- `deleteRecordLabResultLink(recordPath, recordId, relationshipId, signal)` - Unlink a lab result from a record

### Healthcare Providers

- `getPractitioners(signal)` - Get all practitioners
- `getPractitioner(practitionerId, signal)` - Get single practitioner
- `createPractitioner(practitionerData, signal)` - Create practitioner (body must include `specialty_id`)
- `updatePractitioner(practitionerId, practitionerData, signal)` - Update practitioner
- `deletePractitioner(practitionerId, signal)` - Delete practitioner

## Specialty API Service (`specialtyApi.js`)

Non-admin wrapper around `/api/v1/medical-specialties/`. Backs the `SpecialtySelect` dropdown used in the practitioner form.

- `list()` - GET active specialties `[{id, name, description, is_active}]` for dropdown population.
- `create({ name, description })` - POST a new specialty. Returns the new row on 201, or the existing row on 200 if a case-insensitive name match already exists. Rate-limited to 20/hour per user.
- `migrateLegacyCustomSpecialties()` - One-shot localStorage → DB migrator. Reads any names left in `customMedicalSpecialties` from the pre-FK dropdown, POSTs each via `create()`, then clears the key and writes `customMedicalSpecialtiesMigratedAt` as a re-run guard. Called transparently by `SpecialtySelect` on first mount.

## Security API Service (`securityApi.ts`)

The signed-in user's two-factor and session settings, under `/api/v1/users/me/`. Each function throws the `apiService` error, whose `errorCode` selects copy through `authErrorText` in `utils/authErrorCopy.js`.

- `getTwoFactorStatus(signal)` - GET `{totp_enabled, backup_codes_remaining, enrollment_allowed, blocked_reason}`. Wrapped by `hooks/useTwoFactorStatus.ts`.
- `startTotpSetup(currentPassword)` - POST; returns `{secret, otpauth_uri}`. Nothing is turned on yet.
- `confirmTotpSetup(code)` - POST; turns two-factor on, signs out other sessions and returns `{backup_codes}`, shown only once.
- `disableTwoFactor(currentPassword, code)` - POST; `code` may be an authenticator or backup code. Signs out other sessions.
- `regenerateBackupCodes(currentPassword, code)` - POST; returns a new `{backup_codes}` and invalidates the old ones.
- `revokeOtherSessions()` - POST; signs out every other session, this one continues. Remembered browsers ask for a code again.
- `getTrustedDevices(signal)` - GET the browsers that skip the code step: `[{id, user_agent, created_at, last_used_at, expires_at}]`. `utils/describeUserAgent.ts` turns `user_agent` into browser and system names.
- `forgetTrustedDevice(id)` - DELETE; that browser asks for a code at its next sign-in.
- `forgetAllTrustedDevices()` - DELETE; every browser asks for a code at its next sign-in.

The second sign-in step lives in `services/auth/simpleAuthService.js` instead: `login()` returns `{mfaRequired, mfaTicket, methods, rememberDeviceDays}` when a code is due, and `verifyTwoFactor(ticket, code, method, rememberDevice)` finishes the sign-in, asking the server to remember the browser when `rememberDevice` is true. It makes a single request, to the URL that answered the password step, because a resent code is already used.

## Admin API Service (`adminApi.js`)

Specialized service for administrative functions, extending the base API service:

### Dashboard & Monitoring

- `getDashboardStats()` - Get system dashboard statistics
- `getRecentActivity(limit)` - Get recent system activity
- `getSystemHealth()` - Get system health status
- `getSystemMetrics()` - Get detailed system metrics
- `getStorageHealth()` - Get storage system health
- `getFrontendLogHealth()` - Get frontend logging health

### Data Management

- `getAvailableModels()` - Get list of available data models
- `getModelMetadata(modelName)` - Get metadata for specific model
- `getModelRecords(modelName, params)` - Get records with pagination and search
- `getModelRecord(modelName, recordId)` - Get single model record
- `createModelRecord(modelName, data)` - Create new record
- `updateModelRecord(modelName, recordId, data)` - Update record
- `deleteModelRecord(modelName, recordId)` - Delete record

### Bulk Operations

- `bulkDeleteRecords(modelName, recordIds)` - Delete multiple records
- `bulkUpdateRecords(modelName, recordIds, updateData)` - Update multiple records
- `exportModelData(modelName, format)` - Export data in various formats

### System Administration

- `getDetailedStats()` - Get comprehensive system statistics
- `getActivityLog(params)` - Get activity logs with filtering; `login_failed` entries carry `failure_reason`
- `testAdminAccess()` - Verify admin privileges

### User Sign-In Security

- `getSecuritySummary()` - Two-factor state and sign-in lockout keyed by user id; users with neither are absent
- `resetUserTwoFactor(userId)` - Turn off a user's two-factor and end their sessions (204)
- `clearSignInLockout(userId)` - Let a locked-out user try signing in again now (204)
- `getUserLoginHistory(userId, page, perPage)` - Sign-ins and failed sign-ins, newest first

### Settings

- `getAdminSettings()` - Get every admin-editable setting with its value source, plus read-only deployment values
- `updateAdminSettings(changes)` - PATCH changed settings only; a `null` value resets that setting to its env or built-in value
- `getAutoBackupSchedule()` / `updateAutoBackupSchedule(scheduleData)` - Read or change the automatic backup schedule (`preset` plus the field it uses: `interval_hours`, `days_of_week` or `day_of_month`)
- `previewAutoBackupSchedule(previewData)` - Next runs, time zone and disk estimate for a draft schedule and draft retention settings; saves nothing

## Usage

### Main API Service (Recommended)

```javascript
import { apiService } from '../services/api';

// Authentication
const loginResult = await apiService.login(username, password);

// Patient management
const patient = await apiService.getCurrentPatient();
await apiService.updateCurrentPatient(patientData);

// Medical records
const medications = await apiService.getPatientMedications(patientId);
const labResults = await apiService.getLabResults();

// File handling
const file = document.querySelector('input[type="file"]').files[0];
await apiService.uploadLabResultFile(labResultId, file, 'Blood work results');
const blob = await apiService.downloadLabResultFile(fileId);

// With AbortController for request cancellation
const controller = new AbortController();
const data = await apiService.getMedications(controller.signal);
// controller.abort(); // Cancel request if needed
```

### Admin API Service

```javascript
import { adminApiService } from '../services/api/adminApi';

// Dashboard data
const stats = await adminApiService.getDashboardStats();
const health = await adminApiService.getSystemHealth();

// Data management
const models = await adminApiService.getAvailableModels();
const patients = await adminApiService.getModelRecords('Patient', {
  page: 1,
  per_page: 25,
  search: 'john',
});

// Bulk operations
await adminApiService.bulkDeleteRecords('Patient', [1, 2, 3]);
```

### Legacy API Service (Backward Compatibility)

```javascript
import { apiService } from '../services/api.js';
// All existing method calls work exactly the same
const patient = await apiService.getCurrentPatient();
```

## Backward Compatibility

The legacy `api.js` file is maintained for complete backward compatibility. All existing imports will continue to work without changes:

```javascript
import { apiService } from '../services/api';
// All existing method calls work exactly the same
```

The legacy file simply re-exports the main API service from `./api/index.js`, ensuring no breaking changes for existing code.

## Benefits of Current Structure

1. **Comprehensive Coverage**: Single service covers all medical record endpoints
2. **Performance Optimized**: Request queuing and concurrency control prevent server overload
3. **Error Resilience**: Advanced error handling with automatic token cleanup
4. **Development Friendly**: Environment-aware configuration with fallback URLs
5. **Admin Separation**: Dedicated admin service for administrative functions
6. **File Handling**: Built-in support for file uploads/downloads with proper MIME types
7. **Request Cancellation**: AbortController support for all endpoints
8. **Logging Integration**: Comprehensive request/response logging for debugging
9. **Docker Compatible**: Multiple URL fallbacks for containerized environments
10. **Backward Compatible**: Zero breaking changes from previous API versions

## Adding New API Endpoints

To add new medical record endpoints to the main API service:

1. Add the new methods to the `ApiService` class in `index.js`
2. Follow the existing pattern for HTTP methods and error handling
3. Include AbortController signal support for cancellation
4. Add comprehensive JSDoc comments for the new methods

Example:

```javascript
// Vital Signs methods
getVitalSigns(signal) {
  return this.get('/vital-signs/', { signal });
}

getPatientVitalSigns(patientId, signal) {
  return this.get(`/vital-signs/?patient_id=${patientId}`, { signal });
}

createVitalSigns(vitalSignsData, signal) {
  return this.post('/vital-signs/', vitalSignsData, { signal });
}
```

For admin-specific functionality, extend the `AdminApiService` class in `adminApi.js`.

## Error Handling

The API services provide comprehensive error handling:

- **401 Unauthorized**: Automatic token cleanup and user notification (see
  *Background requests* below for the one case that does not eject the user).
  The server keeps 401 for "no valid session"; a wrong current password or code
  typed into a form while signed in is a 400 and never ejects
- **Error codes**: errors from `apiService` carry `status`, `errorCode` (the
  server's `error_code`, or null) and `data` (the error body's `data`, or null; a
  refused password or code puts the tries left there)
- **422 Validation Errors**: Detailed field-level error parsing and user-friendly messages
- **Network Errors**: Graceful handling with multiple URL fallbacks for Docker environments
- **Token Expiration**: Automatic detection and cleanup of expired JWT tokens
- **Request Timeouts**: Built-in timeout handling with user feedback
- **File Upload Errors**: Specific handling for file upload failures
- **Generic Errors**: Fallback error messages for unexpected scenarios

All errors are logged with context information for debugging.

## Authentication & Security

Authentication is handled automatically across all services:

- **JWT Token Management**: Automatic inclusion in request headers
- **Token Validation**: Real-time validation of token expiration
- **Automatic Cleanup**: Expired tokens are automatically removed from storage
- **Request Security**: All authenticated requests include proper Authorization headers
- **OAuth2 Flow**: Login follows FastAPI OAuth2PasswordRequestForm standard
- **Environment Security**: Different security configurations for development and production

The system automatically handles token expiration and prompts users to re-authenticate when necessary.

## Background Requests

A 401 normally ejects the user to the login page. Requests that run unattended -
on a timer, while the user is doing something else - must not, or a transient
auth blip throws someone out of a form mid-edit.

Declare those at the request site:

```javascript
// Polled every 30s; its 401 is logged and swallowed.
apiService.getRecentActivity(patientId, { background: true });

// Same endpoint, user-initiated. Its 401 ejects.
apiService.getRecentActivity(patientId);
```

`background` is accepted by `apiService.request` (and every verb built on it),
`baseApi.get`, and `apiClient` via the request config.

**Declare it at the call site, never in a shared list of endpoints.** The same
function usually serves both a mount and a timer - `Dashboard.jsx` and
`InvitationNotifications.jsx` each do - so the URL cannot distinguish them. An
allowlist keyed on paths exempted the mount loads too, and silently stopped
matching whenever a path changed.

For hooks that poll, keep the flag separate from any "silent" or "quiet" option
that only suppresses error UI: `useAdminData` takes `loadData(silent, { background })`
because its Refresh All buttons pass `silent: true` on a click, which must still
eject.

## Request Management Features

### Performance Optimization

- **Request Queuing**: Prevents overwhelming the server with concurrent requests
- **Concurrency Control**: Maximum 3 simultaneous requests to maintain performance
- **Intelligent Retries**: Multiple URL attempts for Docker compatibility
- **Response Caching**: Efficient handling of repeated requests

### Developer Experience

- **AbortController Support**: All methods support request cancellation
- **Comprehensive Logging**: Detailed request/response logging for debugging
- **Environment Awareness**: Automatic URL selection based on development/production
- **TypeScript Ready**: Well-structured for TypeScript integration
- **Error Context**: Rich error information with request details
