# MediKeep Database Schema Documentation

## Table of Contents
- [Database Overview](#database-overview)
- [Entity Relationship Diagram](#entity-relationship-diagram)
- [Core Tables](#core-tables)
- [Medical Record Tables](#medical-record-tables)
- [Symptom System Tables](#symptom-system-tables)
- [Injury System Tables](#injury-system-tables)
- [Reference Tables](#reference-tables)
- [Family History Tables](#family-history-tables)
- [File Management Tables](#file-management-tables)
- [Sharing & Collaboration Tables](#sharing--collaboration-tables)
- [Notification System Tables](#notification-system-tables)
- [Reporting Tables](#reporting-tables)
- [Admin Tables](#admin-tables)
- [System Tables](#system-tables)
- [Junction Tables](#junction-tables)
- [Data Types Reference](#data-types-reference)
- [Indexes & Performance](#indexes--performance)
- [Constraints](#constraints)
- [Migration Strategy](#migration-strategy)
- [Data Integrity](#data-integrity)

## Database Overview

### Technology Stack
- **Database**: PostgreSQL 15-18
- **ORM**: SQLAlchemy 2.0+
- **Migration Tool**: Alembic
- **Schema Location**: `app/models/models.py`

### Design Principles
1. **Normalized Schema**: Third normal form (3NF) with strategic denormalization
2. **Soft Deletes**: Where appropriate using `is_active` flags
3. **Audit Trails**: All tables include `created_at` and `updated_at` timestamps
4. **Referential Integrity**: Foreign key constraints with appropriate cascade rules
5. **Performance Indexing**: Strategic indexes on foreign keys and frequently queried fields
6. **JSONB Usage**: For flexible, semi-structured data (tags, metadata)

### References Between Records
A record or link only names records of the same patient. The database does not enforce this; the
application does. The upgrade that introduced the check removes stored references that broke it and
keeps them in `removed_record_references` (`table_name`, `row_id`, `column_name`, `removed_data` as
JSON) so that a downgrade can restore them. A restored link is left without any pharmacy or
prescriber deleted since. That table has no model.

### Database Configuration
- **Migration Location**: `alembic/migrations/versions/`
- **Alembic Config**: `alembic.ini`
- **Connection**: PostgreSQL via SQLAlchemy async engine

## Entity Relationship Diagram

```
CORE ENTITIES
┌─────────────┐         ┌──────────────┐         ┌─────────────────┐
│    Users    │────────>│   Patients   │<────────│ UserPreferences │
│             │         │              │         │                 │
│ - id        │         │ - id         │         │ - user_id (FK)  │
│ - username  │         │ - user_id    │         │ - unit_system   │
│ - email     │         │ - owner_user │         │ - paperless_*   │
│ - role      │         │ - first_name │         └─────────────────┘
│ - auth_*    │         │ - last_name  │
└─────────────┘         └──────────────┘
       │                       │
       │                       │
       ├───────────────────────┼──────────────────────┐
       │                       │                      │
       v                       v                      v
┌─────────────┐         ┌──────────────┐      ┌─────────────────┐
│ActivityLog  │         │PatientPhoto  │      │ PatientShares   │
│             │         │              │      │                 │
│ - user_id   │         │ - patient_id │      │ - patient_id    │
│ - action    │         │ - file_path  │      │ - shared_by     │
└─────────────┘         └──────────────┘      │ - shared_with   │
                                               └─────────────────┘

MEDICAL RECORDS HIERARCHY
                        ┌──────────────┐
                        │   Patients   │
                        └──────┬───────┘
                               │
              ┌────────────────┼────────────────┐
              │                │                │
              v                v                v
       ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
       │  Medications │  │  Conditions  │  │  Lab Results │
       │              │  │              │  │              │
       │  - dosage    │  │  - diagnosis │  │  - test_name │
       │  - frequency │  │  - severity  │  │  - status    │
       └──────────────┘  └──────┬───────┘  └──────┬───────┘
                                │                  │
                                │                  v
                         ┌──────┴───────┐   ┌──────────────────┐
                         │  Treatments  │   │LabTestComponents │
                         │  Procedures  │   │                  │
                         │  Encounters  │   │ - value          │
                         └──────────────┘   │ - unit           │
                                            │ - ref_range      │
                                            └──────────────────┘

FAMILY HISTORY
┌──────────────┐         ┌─────────────────┐         ┌──────────────────────┐
│   Patients   │────────>│ FamilyMembers   │────────>│  FamilyConditions    │
│              │         │                 │         │                      │
│              │         │ - relationship  │         │ - condition_name     │
│              │         │ - is_deceased   │         │ - severity           │
└──────────────┘         └─────────────────┘         └──────────────────────┘
                                 │
                                 v
                         ┌─────────────────────┐
                         │FamilyHistoryShares  │
                         │                     │
                         │ - invitation_id     │
                         │ - shared_by/with    │
                         └─────────────────────┘

REFERENCE DATA
┌──────────────┐         ┌──────────────┐         ┌──────────────┐
│  Practices   │────────>│Practitioners │<────────│MedicalSpec.  │
│              │   1:N   │              │   N:1   │              │
│ - name       │         │ - specialty_id│        │ - name       │
│ - locations  │         │ - practice_id│         │ - description│
│ - website    │         │ - rating     │         │ - is_active  │
└──────────────┘         └──────────────┘         └──────────────┘
                                                  ┌──────────────┐
                                                  │  Pharmacies  │
                                                  │              │
                                                  │ - brand      │
                                                  │ - address    │
                                                  └──────────────┘
                                                  ┌──────────────┐
                                                  │  User Tags   │
                                                  │              │
                                                  │ - user_id    │
                                                  │ - tag        │
                                                  └──────────────┘

JUNCTION TABLES (Many-to-Many)
┌────────────────────────┐         ┌──────────────────────────┐
│  LabResultConditions   │         │  ConditionMedications    │
│                        │         │                          │
│ - lab_result_id (FK)   │         │ - condition_id (FK)      │
│ - condition_id (FK)    │         │ - medication_id (FK)     │
│ - relevance_note       │         │ - relevance_note         │
└────────────────────────┘         └──────────────────────────┘
```

## Core Tables

### users
**Purpose**: Central user authentication and account management

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique user identifier |
| username | String | UNIQUE, NOT NULL | User's login name |
| email | String | UNIQUE, NOT NULL | User's email address |
| password_hash | String | NOT NULL | Hashed password |
| full_name | String | NOT NULL | User's full display name |
| role | String | NOT NULL | User role (admin, user, guest) |
| auth_method | String(20) | NOT NULL, DEFAULT 'local' | Auth method: local, sso, hybrid |
| external_id | String(255) | UNIQUE | SSO provider user ID |
| sso_provider | String(50) | | SSO provider name (google, github, oidc) |
| sso_metadata | JSON | | Additional SSO data |
| last_sso_login | DateTime | | Last SSO login timestamp |
| account_linked_at | DateTime | | When account linked to SSO |
| sso_linking_preference | String(20) | | auto_link, create_separate, always_ask |
| active_patient_id | Integer | FK(patients.id), ON DELETE SET NULL | Current patient context |
| session_version | Integer | NOT NULL, DEFAULT 0 | Compared with each JWT's `sv` claim; raising it ends every existing session |
| created_at | DateTime | NOT NULL | Account creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `patient`: One-to-one with Patient (legacy relationship via user_id)
- `owned_patients`: One-to-many with Patient (via owner_user_id)
- `current_patient_context`: Many-to-one with Patient (via active_patient_id)
- `shared_patients_by_me`: One-to-many with PatientShare
- `shared_patients_with_me`: One-to-many with PatientShare
- `preferences`: One-to-one with UserPreferences (cascade delete)
- `notification_channels`: One-to-many with NotificationChannel (cascade delete)

**Indexes**:
- `idx_users_email` on email

**Business Rules**:
- Username and email must be unique across the system
- SSO users may have external_id instead of password_hash
- active_patient_id determines which patient's records are currently active; deleting
  that patient clears it (ON DELETE SET NULL)
- session_version is raised on password change, admin password reset, deactivation,
  turning two-factor off, and "sign out other sessions"

### patients
**Purpose**: Core patient demographic and profile information

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique patient identifier |
| user_id | Integer | FK(users.id), NOT NULL | Associated user account |
| owner_user_id | Integer | FK(users.id), NOT NULL | Patient record owner |
| is_self_record | Boolean | NOT NULL, DEFAULT FALSE | Is this the user's own record |
| family_id | Integer | | Family group ID (future use) |
| relationship_to_self | String | | Use RelationshipToSelf enum (see Enum Reference) |
| privacy_level | String | NOT NULL, DEFAULT 'owner' | Privacy access level |
| external_account_id | Integer | | External account link (future) |
| is_externally_accessible | Boolean | NOT NULL, DEFAULT FALSE | Allow external access |
| first_name | String | NOT NULL | Patient's first name |
| last_name | String | NOT NULL | Patient's last name |
| birth_date | Date | NOT NULL | Date of birth |
| physician_id | Integer | FK(practitioners.id) | Primary care physician |
| blood_type | String | | Blood type (A+, O-, etc.) |
| height | Float | | Height in inches |
| weight | Float | | Weight in lbs |
| gender | String | | Patient's gender |
| address | String | | Patient's address |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `owner`: Many-to-one with User (via owner_user_id)
- `user`: Many-to-one with User (via user_id)
- `practitioner`: Many-to-one with Practitioner
- `medications`: One-to-many with Medication (cascade delete)
- `encounters`: One-to-many with Encounter (cascade delete)
- `lab_results`: One-to-many with LabResult (cascade delete)
- `immunizations`: One-to-many with Immunization (cascade delete)
- `conditions`: One-to-many with Condition (cascade delete)
- `procedures`: One-to-many with Procedure (cascade delete)
- `treatments`: One-to-many with Treatment (cascade delete)
- `allergies`: One-to-many with Allergy (cascade delete)
- `vitals`: One-to-many with Vitals (cascade delete)
- `emergency_contacts`: One-to-many with EmergencyContact (cascade delete)
- `family_members`: One-to-many with FamilyMember (cascade delete)
- `insurances`: One-to-many with Insurance (cascade delete)
- `symptoms`: One-to-many with Symptom (cascade delete)
- `injuries`: One-to-many with Injury (cascade delete)
- `blood_donations`: One-to-many with BloodDonation (cascade delete)
- `imaging_studies`: One-to-many with ImagingStudy (cascade delete)
- `shares`: One-to-many with PatientShare (cascade delete)
- `photo`: One-to-one with PatientPhoto (cascade delete)

**Indexes**:
- `idx_patients_owner_user_id` on owner_user_id

**Business Rules**:
- Patient records must have an owner (owner_user_id)
- is_self_record is TRUE when user_id equals owner_user_id
- All related medical records cascade delete when patient is deleted

### user_preferences
**Purpose**: User-specific preferences and settings including Paperless-ngx integration

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique preference record ID |
| user_id | Integer | FK(users.id), NOT NULL, UNIQUE | Associated user |
| unit_system | String | NOT NULL, DEFAULT 'imperial' | imperial or metric |
| session_timeout_minutes | Integer | NOT NULL, DEFAULT 30 | Session timeout duration |
| language | String(10) | NULL | ISO 639-1 UI language; NULL means the user never chose one, so browser detection applies |
| paperless_enabled | Boolean | NOT NULL, DEFAULT FALSE | Enable Paperless integration |
| paperless_url | String(500) | | Paperless-ngx instance URL |
| paperless_api_token_encrypted | Text | | Encrypted API token |
| paperless_username_encrypted | Text | | Encrypted username |
| paperless_password_encrypted | Text | | Encrypted password |
| default_storage_backend | String(20) | NOT NULL, DEFAULT 'local' | local or paperless |
| paperless_auto_sync | Boolean | NOT NULL, DEFAULT FALSE | Auto-sync to Paperless |
| paperless_sync_tags | Boolean | NOT NULL, DEFAULT TRUE | Sync tags to Paperless |
| blood_donation_intervals | JSON | NULL | Per-type minimum days between blood donations (overrides defaults) |
| hemoglobin_unit | String(10) | NULL | Unit for blood donation hemoglobin: `g_dl`, `g_l` or `mmol_l` (NULL = g/dL) |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `user`: One-to-one with User (back_populates)

**Business Rules**:
- One preference record per user (UNIQUE constraint on user_id)
- Paperless credentials stored encrypted
- Cascade delete with user account

### user_totp
**Purpose**: A user's authenticator-app (TOTP) secret

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique ID |
| user_id | Integer | FK(users.id) ON DELETE CASCADE, NOT NULL, UNIQUE | Owner |
| secret_encrypted | Text | NOT NULL | Base32 secret, Fernet-encrypted with a key derived from `SECRET_KEY` and `MFA_SALT` |
| enabled_at | DateTime | NULL | When setup was confirmed; NULL means setup was started but not finished |
| last_used_step | BigInteger | NULL | Highest 30-second step accepted, so a code works once |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Business Rules**:
- Two-factor is on for a user only when a row exists with enabled_at set
- last_used_step is only ever raised, with a conditional UPDATE, so two requests with
  one code cannot both pass
- A changed `SECRET_KEY` makes the secret unreadable; the user signs in with a backup
  code, or an operator runs `app/scripts/reset_user_mfa.py`
- No ORM relationship on User: removed by the FK cascade and explicitly by the user
  deletion service

### user_backup_codes
**Purpose**: Single-use two-factor recovery codes

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique ID |
| user_id | Integer | FK(users.id) ON DELETE CASCADE, NOT NULL | Owner |
| code_hash | String(100) | NOT NULL | bcrypt hash of the normalized code |
| used_at | DateTime | NULL | When the code was used; NULL means still available |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Indexes**:
- `idx_user_backup_codes_user_id` on user_id

**Business Rules**:
- Ten per user, replaced as a set on regenerate
- Hashed with bcrypt rather than encrypted, so they keep working after `SECRET_KEY` changes
- Marked used with a conditional UPDATE, so a code cannot be used twice

### trusted_devices
**Purpose**: Browsers that may skip the second sign-in step for a while ("remember this device")

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique ID |
| user_id | Integer | FK(users.id) ON DELETE CASCADE, NOT NULL | Owner |
| token_hash | String(64) | NOT NULL, UNIQUE | SHA-256 of the `medapp_trusted_device_<user id>` cookie value; the value itself is never stored |
| user_agent | String(255) | NULL | Browser's user agent when it was remembered, for the Settings list |
| session_version | Integer | NOT NULL | The user's `session_version` when remembered |
| expires_at | DateTime | NOT NULL | End of the `TWO_FACTOR_REMEMBER_DAYS` window |
| last_used_at | DateTime | NULL | Last sign-in that skipped the code |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Indexes**:
- `idx_trusted_devices_user_id` on user_id

**Business Rules**:
- Trusted only while session_version matches the user's, so anything that ends the
  user's sessions also ends trust in every device
- Also untrusted once older than `TWO_FACTOR_REMEMBER_DAYS`, so shortening the setting
  applies to devices remembered before
- Expired and outdated rows of a user are deleted when that user remembers a device or
  lists them; turning two-factor off deletes all of them

### activity_log
**Purpose**: Audit trail for user and system activities (referenced in code, table definition in separate migration)

**Business Rules**:
- Logs all critical user actions
- Includes user_id, action type, entity type, entity ID
- Maintains audit trail for compliance

## Medical Record Tables

### medications
**Purpose**: Patient medication records including prescriptions and OTC

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique medication ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Prescribing practitioner |
| pharmacy_id | Integer | FK(pharmacies.id) | Dispensing pharmacy |
| medication_name | String | NOT NULL | Name of medication |
| medication_type | String(20) | NOT NULL, DEFAULT 'prescription' | Use MedicationType enum |
| dosage | String | | Dosage amount (e.g., "10mg") |
| frequency | String | | Frequency (e.g., "twice daily") |
| route | String | | Administration route (oral, injection) |
| indication | String | | What medication treats |
| effective_period_start | Date | | Start date |
| effective_period_end | Date | | End date |
| status | String | | MedicationStatus enum value |
| tags | JSONB | DEFAULT [] | User tags for organization |
| notes | String | | General notes (≤1000 chars) |
| side_effects | String | | Reported side effects (≤1000 chars) |
| reminder_enabled | Boolean | NOT NULL, DEFAULT false | Whether reminder notifications are active |
| reminder_times | JSON | | List of facility-local "HH:MM" times (sorted, deduped, max 12) |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (MedicationStatus enum):
- active
- stopped
- on-hold
- completed
- cancelled

**Type Values** (MedicationType enum):
- prescription
- otc
- supplement
- herbal

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `pharmacy`: Many-to-one with Pharmacy
- `allergies`: One-to-many with Allergy
- `condition_relationships`: One-to-many with ConditionMedication
- `symptom_relationships`: One-to-many with SymptomMedication
- `injury_relationships`: One-to-many with InjuryMedication

**Indexes**:
- `idx_medications_patient_id` on patient_id
- `idx_medications_patient_status` on (patient_id, status)
- `idx_medications_patient_type` on (patient_id, medication_type)
- `idx_medications_reminder_enabled_status` on (reminder_enabled, status) — supports the per-minute reminder scheduler tick

**Business Rules**:
- Patient is required, practitioner is optional (OTC medications)
- Status transitions follow medical workflow
- Tags stored as JSONB array for flexible categorization

### conditions
**Purpose**: Patient medical conditions and diagnoses

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique condition ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Diagnosing practitioner |
| medication_id | Integer | FK(medications.id) | Related medication (legacy) |
| condition_name | String | | Common name of condition |
| diagnosis | String | NOT NULL | Formal diagnosis |
| notes | String | | Additional notes |
| onset_date | Date | | When first diagnosed |
| status | String | NOT NULL | ConditionStatus enum value |
| end_date | Date | | Resolution date |
| severity | String | | SeverityLevel enum value |
| icd10_code | String | | ICD-10 diagnosis code |
| snomed_code | String | | SNOMED CT code |
| code_description | String | | Medical code description |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (ConditionStatus enum):
- active
- inactive
- resolved
- chronic
- recurrence
- relapse

**Severity Values** (SeverityLevel enum):
- none
- mild
- moderate
- severe
- life-threatening

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `medication`: Many-to-one with Medication (legacy FK)
- `treatments`: One-to-many with Treatment
- `procedures`: One-to-many with Procedure
- `lab_result_relationships`: One-to-many with LabResultCondition
- `medication_relationships`: One-to-many with ConditionMedication
- `symptom_relationships`: One-to-many with SymptomCondition
- `injury_relationships`: One-to-many with InjuryCondition

**Indexes**:
- `idx_conditions_patient_id` on patient_id
- `idx_conditions_patient_status` on (patient_id, status)

**Business Rules**:
- Diagnosis is required field
- end_date only set when status is 'resolved'
- Medical codes (ICD-10, SNOMED) optional but recommended

### lab_results
**Purpose**: Laboratory test orders and results

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique lab result ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Ordering practitioner |
| test_name | String | NOT NULL | Name/description of test |
| test_code | String | | Test code (LOINC, CPT) |
| test_category | String | | blood work, imaging, pathology |
| test_type | String | | routine, emergency, etc. |
| facility | String | | Testing facility name |
| status | String | NOT NULL, DEFAULT 'ordered' | LabResultStatus enum value |
| labs_result | String | | Result interpretation (normal, abnormal) |
| ordered_date | Date | | When test was ordered |
| completed_date | Date | | When results received |
| notes | Text | | Additional notes |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | | Record creation timestamp, set on create; empty on rows saved before it was set automatically |
| updated_at | DateTime | | Last modification timestamp, set on create and update; empty on rows saved before it was set automatically |

**Status Values** (LabResultStatus enum):
- ordered
- in_progress
- completed
- cancelled

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `files`: One-to-many with LabResultFile (cascade delete)
- `condition_relationships`: One-to-many with LabResultCondition (cascade delete)
- `test_components`: One-to-many with LabTestComponent (cascade delete)

**Indexes**:
- `idx_lab_results_patient_id` on patient_id
- `idx_lab_results_patient_date` on (patient_id, completed_date)

**Business Rules**:
- Status workflow: ordered -> in_progress -> completed
- completed_date set when status changes to 'completed'
- Test components track individual values within result

### lab_test_components
**Purpose**: Individual test values within a lab result

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique component ID |
| lab_result_id | Integer | FK(lab_results.id), NOT NULL | Parent lab result |
| test_name | String | NOT NULL | Component name (e.g., "WBC") |
| abbreviation | String | | Short form (e.g., "WBC") |
| test_code | String | | LOINC or other code |
| value | Float | NOT NULL | Numeric test value |
| unit | String | NOT NULL | Unit of measurement |
| ref_range_min | Float | | Reference range minimum |
| ref_range_max | Float | | Reference range maximum |
| ref_range_text | String | | Text range for non-numeric |
| status | String | | normal, high, low, critical |
| category | String | | hematology, chemistry, etc. |
| display_order | Integer | | Sort order for display |
| canonical_test_name | String | | Standardized test name for trending |
| notes | Text | | Component-specific notes |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `lab_result`: Many-to-one with LabResult

**Indexes**:
- `idx_lab_test_components_lab_result_id` on lab_result_id
- `idx_lab_test_components_status` on status
- `idx_lab_test_components_category` on category
- `ix_lab_test_components_canonical_test_name` on canonical_test_name
- `idx_lab_test_components_lab_result_status` on (lab_result_id, status)
- `idx_lab_test_components_lab_result_category` on (lab_result_id, category)
- `idx_lab_test_components_test_name_text` on test_name
- `idx_lab_test_components_abbreviation_text` on abbreviation

**Business Rules**:
- Cascade deletes with parent lab_result
- Status auto-calculated from value vs. reference range
- display_order used for consistent UI presentation
- canonical_test_name links to standardized_tests for consistent trending across lab results

### lab_result_files
**Purpose**: File attachments for lab results (PDFs, images)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique file ID |
| lab_result_id | Integer | FK(lab_results.id) | Associated lab result |
| file_name | String | NOT NULL | Original filename |
| file_path | String | NOT NULL | Server file path |
| file_type | String | NOT NULL | MIME type |
| file_size | Integer | | Size in bytes |
| description | String | | Optional file description |
| uploaded_at | DateTime | NOT NULL | Upload timestamp |

**Relationships**:
- `lab_result`: Many-to-one with LabResult

**Business Rules**:
- Cascade deletes with parent lab_result
- File type validated on upload
- File size limits enforced (15MB max)

### allergies
**Purpose**: Patient allergy information

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique allergy ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| medication_id | Integer | FK(medications.id) | Related medication if applicable |
| allergen | String | NOT NULL | Allergen name |
| reaction | String | NOT NULL | Reaction description |
| severity | String | | SeverityLevel enum value |
| onset_date | Date | | When first noted |
| status | String | | AllergyStatus enum value |
| notes | String | | Additional notes |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (AllergyStatus enum):
- active
- inactive
- resolved
- unconfirmed

**Relationships**:
- `patient`: Many-to-one with Patient
- `medication`: Many-to-one with Medication

**Indexes**:
- `idx_allergies_patient_id` on patient_id

**Business Rules**:
- Allergen is required; a missing reaction is stored as an empty string
- medication_id set when allergy is to a specific medication
- Critical allergies should be flagged with severe/life-threatening severity

### vitals
**Purpose**: Patient vital signs and measurements

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique vitals record ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Recording practitioner |
| recorded_date | DateTime | NOT NULL | When vitals recorded |
| systolic_bp | Integer | | Systolic blood pressure (mmHg) |
| diastolic_bp | Integer | | Diastolic blood pressure (mmHg) |
| heart_rate | Integer | | Heart rate (bpm) |
| temperature | Float | | Body temperature (Fahrenheit) |
| weight | Float | | Weight (lbs) |
| height | Float | | Height (inches) |
| oxygen_saturation | Float | | SpO2 percentage |
| respiratory_rate | Integer | | Breaths per minute |
| blood_glucose | Float | | Blood glucose (mg/dL) |
| glucose_context | String | nullable | Context for glucose reading (fasting, before_meal, after_meal, random) |
| a1c | Float | | Hemoglobin A1C (%) |
| bmi | Float | | Body Mass Index (calculated) |
| pain_scale | Integer | | Pain scale 0-10 |
| notes | Text | | Additional notes |
| location | String | | Where recorded (home, clinic) |
| device_used | String | | Measurement device |
| blood_donation_id | Integer | FK(blood_donations.id, ON DELETE CASCADE), UNIQUE, nullable | Set on the reading kept in step with a blood donation; NULL for readings entered by hand |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner

**Indexes**:
- `idx_vitals_patient_id` on patient_id
- `idx_vitals_blood_donation_id` on blood_donation_id (unique)

**Business Rules**:
- At least one vital measurement required
- BMI derived by the server from the row's weight and height (client values ignored); null when either is missing or the result is outside 10-100. A legacy BMI stored without both measurements is kept until weight or height changes
- recorded_date tracks when measurement was taken
- A reading with `blood_donation_id` set is changed only through its blood donation; updating or
  deleting it through `/vitals` is refused (409)

### immunizations
**Purpose**: Patient vaccination records

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique immunization ID |
| patient_id | Integer | FK(patients.id) | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Administering practitioner |
| vaccine_name | String | NOT NULL | Vaccine name |
| vaccine_trade_name | String | | Formal/trade name |
| date_administered | Date | NOT NULL | Administration date |
| dose_number | Integer | | Dose in series |
| ndc_number | String | | NDC number |
| lot_number | String | | Vaccine lot number |
| manufacturer | String | | Vaccine manufacturer |
| site | String | | Injection site |
| route | String | | Route of administration |
| expiration_date | Date | | Vaccine expiration |
| location | String | | Where administered |
| notes | Text | | Additional notes |
| tags | JSONB | DEFAULT [] | User tags |
| standardized_vaccine_id | Integer | FK(standardized_vaccines.id) ON DELETE SET NULL, NULLABLE | Optional link to the StandardizedVaccine library entry the user picked from the form autocomplete. NULL for free-text records or records created before the vaccine library was introduced. |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `standardized_vaccine`: Many-to-one with StandardizedVaccine (optional; SET NULL on parent delete)

**Indexes**:
- `idx_immunizations_patient_id` on patient_id
- `idx_immunizations_standardized_vaccine_id` on standardized_vaccine_id

**Business Rules**:
- Vaccine name and administration date required
- Lot number and expiration important for recall tracking
- `standardized_vaccine_id` is optional; free-text `vaccine_name` is still accepted for entries not in the vaccine library

### procedures
**Purpose**: Medical procedures performed on patient

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique procedure ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Performing practitioner |
| condition_id | Integer | FK(conditions.id) | Related condition |
| procedure_name | String | NOT NULL | Procedure name |
| procedure_type | String | | surgical, diagnostic, etc. |
| procedure_code | String | | CPT code |
| date | Date | NOT NULL | Procedure date |
| description | String | | Procedure description |
| status | String | | ProcedureStatus enum value |
| outcome | String | | ProcedureOutcome enum value |
| notes | String | | Additional notes |
| facility | String | | Facility where performed |
| procedure_setting | String | | outpatient, inpatient, office |
| procedure_complications | String | | Complications that occurred |
| procedure_duration | Integer | | Duration in minutes |
| anesthesia_type | String | | local, regional, general |
| anesthesia_notes | String | | Anesthesia notes |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (ProcedureStatus enum):
- scheduled
- in_progress
- completed
- cancelled
- postponed

**Outcome Values** (ProcedureOutcome enum):
- successful
- abnormal
- complications
- inconclusive
- pending

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `condition`: Many-to-one with Condition
- `injury_relationships`: One-to-many with InjuryProcedure

**Indexes**:
- `idx_procedures_patient_id` on patient_id

**Business Rules**:
- Procedure name and date required
- condition_id links procedure to diagnosis
- Status workflow: scheduled -> in_progress -> completed (or postponed/cancelled)

### treatments
**Purpose**: Patient treatment plans and therapies

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique treatment ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Prescribing practitioner |
| condition_id | Integer | FK(conditions.id) | Related condition |
| treatment_name | String | NOT NULL | Treatment name |
| treatment_type | String | | Type of treatment (optional) |
| start_date | Date | | Treatment start date (optional) |
| end_date | Date | | Treatment end date |
| status | String | | TreatmentStatus enum value |
| treatment_category | String | | inpatient, outpatient |
| notes | String | | Additional notes |
| frequency | String | | Treatment frequency |
| outcome | String | | Expected/actual outcome |
| description | String | | Treatment description |
| location | String | | Where administered |
| dosage | String | | Treatment dosage |
| mode | String | NOT NULL, DEFAULT 'simple' | Treatment mode: 'simple' or 'advanced' |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Mode Values**:
- `simple` (default) - Basic treatment tracking with schedule and dosage on the treatment itself
- `advanced` - Medication-centric treatment plan where dosage/schedule lives on per-medication overrides

**Status Values** (TreatmentStatus enum):
- planned
- active
- in_progress
- completed
- cancelled
- on_hold

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `condition`: Many-to-one with Condition
- `medication_relationships`: One-to-many with TreatmentMedication
- `encounter_relationships`: One-to-many with TreatmentEncounter
- `lab_result_relationships`: One-to-many with TreatmentLabResult
- `equipment_relationships`: One-to-many with TreatmentEquipment
- `symptom_relationships`: One-to-many with SymptomTreatment
- `injury_relationships`: One-to-many with InjuryTreatment

**Business Rules**:
- Treatment name is required; type and start date are optional
- end_date set when status changes to completed
- condition_id links treatment to diagnosis
- Mode defaults to 'simple' for backwards compatibility; existing treatments are unaffected

### encounters
**Purpose**: Medical encounters/visits between patient and practitioner

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique encounter ID |
| patient_id | Integer | FK(patients.id) | Associated patient |
| practitioner_id | Integer | FK(practitioners.id) | Attending practitioner |
| reason | String | NOT NULL | Reason for encounter |
| date | Date | NOT NULL | Encounter date |
| notes | String | | Additional notes |
| visit_type | String | | annual checkup, follow-up, etc. |
| chief_complaint | String | | Primary patient concern |
| diagnosis | String | | Clinical assessment |
| treatment_plan | String | | Recommended treatment |
| follow_up_instructions | String | | Follow-up care |
| duration_minutes | Integer | | Visit duration |
| location | String | | office, hospital, telehealth |
| priority | String | | EncounterPriority enum value |
| visit_time | Time | | Facility-local start time; null means all day |
| reminder_enabled | Boolean | NOT NULL, DEFAULT false | Visit reminders on |
| reminder_offsets | JSON | | Minutes before the visit start, sorted |
| reminder_include_details | Boolean | NOT NULL, DEFAULT false | Add practitioner and location to reminders |
| tags | JSONB | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Priority Values** (EncounterPriority enum):
- routine
- urgent
- emergency

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner`: Many-to-one with Practitioner
- `condition_relationships`: One-to-many with EncounterCondition; a visit's conditions are its `encounter_conditions` links (there is no `condition_id` column)

**Indexes**:
- `idx_encounters_patient_id` on patient_id
- `idx_encounters_reminder_enabled_date` on (reminder_enabled, date), for the visit reminder scheduler

**Business Rules**:
- Reason and date are required
- Priority determines scheduling urgency
- chief_complaint is patient's primary concern

### emergency_contacts
**Purpose**: Patient emergency contact information

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique contact ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| name | String | NOT NULL | Contact's full name |
| relationship | String | NOT NULL | spouse, parent, child, friend |
| phone_number | String | NOT NULL | Primary phone |
| secondary_phone | String | | Secondary phone |
| email | String | | Email address |
| is_primary | Boolean | NOT NULL, DEFAULT FALSE | Primary emergency contact |
| is_active | Boolean | NOT NULL, DEFAULT TRUE | Active status |
| address | String | | Contact's address |
| notes | String | | Additional notes |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `patient`: Many-to-one with Patient

**Business Rules**:
- Name, relationship, and phone required
- Only one is_primary contact per patient
- is_active allows soft delete of outdated contacts

### insurance
**Purpose**: Patient insurance policy information

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique insurance ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| practitioner_id | Integer | FK(practitioners.id), ON DELETE SET NULL | Linked Primary Care Physician (medical insurance) |
| insurance_type | String | NOT NULL | InsuranceType enum value |
| company_name | String | NOT NULL | Insurance company name |
| employer_group | String | | Employer/group name |
| member_name | String | NOT NULL | Member name on policy |
| member_id | String | NOT NULL | Member ID number |
| group_number | String | | Group number |
| plan_name | String | | Plan name |
| policy_holder_name | String | | Policy holder if different |
| relationship_to_holder | String | | self, spouse, child, dependent |
| effective_date | Date | NOT NULL | Coverage start date |
| expiration_date | Date | | Coverage end date |
| status | String | NOT NULL, DEFAULT 'active' | InsuranceStatus enum value |
| is_primary | Boolean | NOT NULL, DEFAULT FALSE | Primary insurance flag |
| coverage_details | JSON | | Copays, deductibles, etc. |
| contact_info | JSON | | Phone, address, website |
| notes | Text | | Additional notes |
| tags | JSON | | User-defined tags (list of strings, max 15) |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Insurance Type Values** (InsuranceType enum):
- medical
- dental
- vision
- prescription

**Status Values** (InsuranceStatus enum):
- active
- inactive
- expired
- pending

**Relationships**:
- `patient`: Many-to-one with Patient
- `practitioner_id`: Optional many-to-one with Practitioner (Primary Care Physician)

**Business Rules**:
- Insurance type, company, member name/ID, and effective date required
- Only one is_primary insurance per insurance_type per patient
- coverage_details stores type-specific data (BIN/PCN for prescription)
- practitioner_id links the PCP to a real Practitioner record via the same
  autocomplete/inline-create picker used elsewhere (e.g. lab result ordering
  practitioner). Legacy records may still carry a free-text PCP name at
  `coverage_details.primary_care_physician`; this is preserved (not
  auto-migrated) and used as a display fallback only when practitioner_id
  is unset.

### blood_donations
**Purpose**: Patient blood donation records with optional pre-donation screening values

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique blood donation ID |
| patient_id | Integer | FK(patients.id, ON DELETE CASCADE), NOT NULL | Associated patient |
| donation_date | Date | NOT NULL | Date of the donation |
| donation_type | String(50) | NOT NULL | DonationType enum value |
| location | String | | Where the donation took place |
| systolic_bp | Integer | | Systolic blood pressure (mmHg) |
| diastolic_bp | Integer | | Diastolic blood pressure (mmHg) |
| temperature | Float | | Body temperature (Fahrenheit) |
| hemoglobin | Float | | Hemoglobin (g/dL) |
| notes | Text | | Additional notes |
| tags | JSON | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Donation Type Values** (DonationType enum):
- whole_blood
- plasma
- platelets
- double_red_cells

**Relationships**:
- `patient`: Many-to-one with Patient
- `vitals_reading`: One-to-one with Vitals (`vitals.blood_donation_id`, deleted with the donation)

**Indexes**:
- `idx_blood_donations_patient_date` on (patient_id, donation_date)

**Business Rules**:
- Donation date and type are required; the date cannot be in the future
- Screening values are optional; systolic must be greater than diastolic when both are set
- Temperature is always stored in Fahrenheit and converted for display
- Hemoglobin is always stored in g/dL and converted to `user_preferences.hemoglobin_unit` for display
- Saving a donation keeps a Vitals reading in step with its systolic, diastolic and temperature values
  (`app/services/blood_donation_vitals.py`), in the same transaction. The reading is dated to the donation
  at 12:00 UTC and is removed when all three are cleared or the donation is deleted. Values outside the
  Vitals limits (systolic 60-250, diastolic 30-150, temperature 80-115) are left out, and so is a
  measurement that a reading entered by hand already records for the patient on the same UTC day with the
  same value (blood pressure is compared as one measurement). That check applies when a measurement is
  first added to the reading; one the reading already holds keeps following the donation. Hemoglobin is
  not carried over
- Eligibility is computed, not stored: the latest of donation date plus the per-type interval over all donations
  from `user_preferences.blood_donation_intervals` (defaults: whole_blood 56, plasma 14,
  platelets 14, double_red_cells 112 days)

## Imaging Tables

DICOM files live on disk at
`{UPLOAD_DIR}/imaging/{patient_id}/{study_instance_uid}/{series_instance_uid}/{sop_instance_uid}.dcm`.
The server builds every path component; UIDs are validated as DICOM UIDs (digits and
dots, at most 64 characters) before use. Header values are PHI and are never logged.

### imaging_studies
**Purpose**: One imaging exam per row, with fields read from its DICOM headers

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique study ID |
| patient_id | Integer | FK(patients.id, ON DELETE CASCADE), NOT NULL | Associated patient |
| study_instance_uid | String(64) | NOT NULL | DICOM Study Instance UID |
| study_date | Date | | Study date from the header |
| modalities | JSON | DEFAULT [] | Modalities across the study's series (e.g. ["CT"]) |
| body_part | String(64) | | Body part examined |
| study_description | String(255) | | Study description |
| accession_number | String(64) | | Accession number |
| institution_name | String(255) | | Performing institution |
| referring_physician | String(255) | | Referring physician name |
| title | String(255) | | User-chosen name, shown instead of study_description when set |
| notes | Text | | User notes |
| report_text | Text | | Radiologist's report, pasted by the user |
| tags | JSON | DEFAULT [] | User tags |
| practitioner_id | Integer | FK(practitioners.id, ON DELETE SET NULL) | Optional practitioner |
| source_file_id | Integer | FK(entity_files.id, ON DELETE SET NULL) | Attachment the study was first imported from (migration `5b9e3c1d7a24`) |
| series_count | Integer | NOT NULL | Number of series |
| instance_count | Integer | NOT NULL | Number of stored images |
| total_size | BigInteger | NOT NULL | Total bytes on disk |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Constraints and Indexes**:
- `uq_imaging_studies_patient_study_uid` UNIQUE (patient_id, study_instance_uid)
- `idx_imaging_studies_patient_date` on (patient_id, study_date)
- `idx_imaging_studies_practitioner_id`
- `idx_imaging_studies_source_file_id`

**Relationships**:
- `patient`: Many-to-one with Patient
- `series`: One-to-many with ImagingSeries (cascade delete)
- `encounter_relationships`, `procedure_relationships`, `condition_relationships`,
  `lab_result_relationships`: links to visits, procedures, conditions and lab results (see
  `imaging_study_procedures, imaging_study_conditions, imaging_study_lab_results` and the
  encounter link tables); migration `16d3c7fd61b7` moved the former single `procedure_id` and
  `encounter_id` columns into them, and `7c2e9a4f1b53` added the lab result table

### imaging_study_procedures, imaging_study_conditions, imaging_study_lab_results
**Purpose**: Many-to-many links from an imaging study to procedures, conditions and lab
results. The tables share one shape (`ImagingStudyLinkMixin` in `app/models/associations.py`).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| imaging_study_id | Integer | FK(imaging_studies.id) ON DELETE CASCADE, NOT NULL | Associated study |
| procedure_id / condition_id / lab_result_id | Integer | FK(<record table>.id) ON DELETE CASCADE, NOT NULL | Associated record (one column per table) |
| relevance_note | String | | Optional note for this link (max 500 characters via the API) |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Indexes and Constraints** (`<key>` is procedure, condition or lab_result):
- `idx_imaging_study_<key>_imaging_study_id`, `idx_imaging_study_<key>_<key>_id`
- `uq_imaging_study_<key>` UNIQUE on (imaging_study_id, record column)

**Business Rules**:
- The study and the record must belong to the same patient; moving a study removes its links
- Cascade deletes with either parent; deleting a link never deletes either record

### imaging_series
**Purpose**: One series (a run of images) within a study

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique series ID |
| study_id | Integer | FK(imaging_studies.id, ON DELETE CASCADE), NOT NULL | Parent study |
| series_instance_uid | String(64) | NOT NULL | DICOM Series Instance UID |
| modality | String(16) | | Modality (CT, MR, US, ...) |
| series_number | Integer | | Series number |
| series_description | String(255) | | Series description |
| instance_count | Integer | NOT NULL | Number of images |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Constraints and Indexes**:
- `uq_imaging_series_study_series_uid` UNIQUE (study_id, series_instance_uid), which
  also serves lookups by study_id

### imaging_instances
**Purpose**: One stored DICOM file (an image, possibly multi-frame)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique instance ID |
| series_id | Integer | FK(imaging_series.id, ON DELETE CASCADE), NOT NULL | Parent series |
| sop_instance_uid | String(64) | NOT NULL | DICOM SOP Instance UID |
| instance_number | Integer | | Instance number (slice order) |
| file_path | String | NOT NULL | Path of the stored file |
| file_size | BigInteger | NOT NULL | File size in bytes |
| transfer_syntax_uid | String(64) | | Transfer syntax (compression) |
| rows | Integer | | Image rows |
| cols | Integer | | Image columns |
| number_of_frames | Integer | | Frames, for multi-frame images |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Constraints and Indexes**:
- `uq_imaging_instances_series_sop_uid` UNIQUE (series_id, sop_instance_uid); a
  re-import skips images already stored; also serves lookups by series_id

**Business Rules**:
- Deleting a study removes its rows (cascade) and moves its directory to trash as one
  entry, named `imaging_{patient_id}_{study_instance_uid}`
- Deleting a patient or an account does the same for every study of the deleted patients

## Symptom System Tables

### symptoms
**Purpose**: Parent symptom definitions/types (e.g., "Migraine", "Back Pain")

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique symptom ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| symptom_name | String(200) | NOT NULL | Name of the symptom |
| category | String(100) | | Category (e.g., "Neurological", "Gastrointestinal") |
| status | String(50) | NOT NULL, DEFAULT 'active' | SymptomStatus enum value |
| is_chronic | Boolean | NOT NULL, DEFAULT FALSE | Whether symptom is chronic |
| first_occurrence_date | Date | NOT NULL | Date of first occurrence |
| last_occurrence_date | Date | | Date of most recent occurrence |
| typical_triggers | JSON | DEFAULT [] | Common triggers for this symptom |
| general_notes | Text | | General notes about the symptom |
| tags | JSON | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (SymptomStatus enum):
- active
- resolved
- recurring

**Relationships**:
- `patient`: Many-to-one with Patient
- `occurrences`: One-to-many with SymptomOccurrence (cascade delete)
- `condition_relationships`: One-to-many with SymptomCondition (cascade delete)
- `medication_relationships`: One-to-many with SymptomMedication (cascade delete)
- `treatment_relationships`: One-to-many with SymptomTreatment (cascade delete)

**Indexes**:
- `idx_symptoms_patient_id` on patient_id
- `idx_symptoms_patient_name` on (patient_id, symptom_name)
- `idx_symptoms_status` on status
- `idx_symptoms_is_chronic` on is_chronic

**Business Rules**:
- Symptom name and first occurrence date are required
- Individual episodes tracked in SymptomOccurrence table
- Chronic symptoms flagged with is_chronic
- Cascade deletes all related occurrences and junction table entries

### symptom_occurrences
**Purpose**: Individual episodes/occurrences of a symptom

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique occurrence ID |
| symptom_id | Integer | FK(symptoms.id), NOT NULL | Parent symptom |
| occurrence_date | Date | NOT NULL | Date of this episode |
| severity | String(50) | NOT NULL | SymptomSeverity enum value |
| pain_scale | Integer | | Pain scale 0-10 |
| duration | String(100) | | Duration description (e.g., "30 minutes", "2 hours") |
| time_of_day | String(50) | | morning, afternoon, evening, night (legacy) |
| occurrence_time | Time | | Precise time when episode started |
| location | String(200) | | Body part/area affected |
| triggers | JSON | DEFAULT [] | Specific triggers for this occurrence |
| relief_methods | JSON | DEFAULT [] | What helped relieve symptoms |
| associated_symptoms | JSON | DEFAULT [] | Other symptoms present during episode |
| impact_level | String(50) | | no_impact, mild, moderate, severe, debilitating |
| resolved_date | Date | | When episode resolved |
| resolved_time | Time | | Time when episode resolved |
| resolution_notes | Text | | Notes about resolution |
| notes | Text | | Notes specific to this occurrence |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Severity Values** (SymptomSeverity enum):
- none
- mild
- moderate
- severe
- critical

**Relationships**:
- `symptom`: Many-to-one with Symptom

**Indexes**:
- `idx_symptom_occ_symptom_id` on symptom_id
- `idx_symptom_occ_date` on occurrence_date
- `idx_symptom_occ_severity` on severity
- `idx_symptom_occ_symptom_date` on (symptom_id, occurrence_date)

**Business Rules**:
- Each occurrence is linked to a parent symptom
- Cascade deletes with parent symptom
- Tracks detailed episode information including triggers, relief methods, and impact

## Injury System Tables

### injury_types
**Purpose**: Reusable injury type definitions for dropdown selection

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique injury type ID |
| name | String(100) | NOT NULL, UNIQUE | Injury type name |
| description | String(300) | | Description of injury type |
| is_system | Boolean | NOT NULL, DEFAULT FALSE | System-defined (cannot be deleted) |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `injuries`: One-to-many with Injury

**Indexes**:
- `idx_injury_types_name` on name
- `idx_injury_types_is_system` on is_system

**Business Rules**:
- Injury type names must be unique
- System types (is_system=True) are seeded defaults and cannot be deleted
- Users can create custom injury types

### injuries
**Purpose**: Patient injury records (sprains, fractures, burns, etc.)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique injury ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| injury_name | String(300) | NOT NULL | Name/description of injury |
| injury_type_id | Integer | FK(injury_types.id) | Injury type reference |
| body_part | String(100) | NOT NULL | Affected body part |
| laterality | String(20) | | Laterality enum value |
| date_of_injury | Date | | Date injury occurred |
| mechanism | String(500) | | How the injury occurred |
| severity | String(50) | | SeverityLevel enum value |
| status | String(50) | NOT NULL, DEFAULT 'active' | InjuryStatus enum value |
| treatment_received | Text | | Treatment description |
| recovery_notes | Text | | Recovery progress notes |
| practitioner_id | Integer | FK(practitioners.id) | Treating practitioner |
| notes | Text | | Additional notes |
| tags | JSON | DEFAULT [] | User tags |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Status Values** (InjuryStatus enum):
- active - Currently being treated
- healing - In recovery
- resolved - Fully healed
- chronic - Long-term/permanent effects

**Laterality Values** (Laterality enum):
- left
- right
- bilateral
- not_applicable

**Relationships**:
- `patient`: Many-to-one with Patient
- `injury_type`: Many-to-one with InjuryType
- `practitioner`: Many-to-one with Practitioner
- `medication_relationships`: One-to-many with InjuryMedication (cascade delete)
- `condition_relationships`: One-to-many with InjuryCondition (cascade delete)
- `treatment_relationships`: One-to-many with InjuryTreatment (cascade delete)
- `procedure_relationships`: One-to-many with InjuryProcedure (cascade delete)

**Indexes**:
- `idx_injuries_patient_id` on patient_id
- `idx_injuries_patient_status` on (patient_id, status)
- `idx_injuries_injury_type` on injury_type_id
- `idx_injuries_date` on date_of_injury

**Business Rules**:
- Injury name and body part are required
- Date of injury is optional (user may not remember exact date)
- Laterality specifies which side of body (left, right, bilateral, or not applicable)
- Can be linked to medications, conditions, treatments, and procedures through junction tables

## Reference Tables

### practices
**Purpose**: Medical practice/clinic directory that practitioners belong to

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique practice ID |
| name | String | NOT NULL, UNIQUE | Practice/clinic name |
| phone_number | String | | Contact phone |
| fax_number | String | | Fax number |
| website | String | | Website URL |
| patient_portal_url | String | | Patient portal URL |
| notes | Text | | Additional notes |
| locations | JSON | | Array of location objects (label, address, city, state, zip, phone) |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `practitioners`: One-to-many with Practitioner (via `practice_id` FK)

**Business Rules**:
- Practice name is required and must be unique (case-insensitive)
- Name must be 2-150 characters
- Locations are stored as a JSON array of objects with optional fields: label, address, city, state, zip, phone
- Deleting a practice sets `practice_id` to NULL on linked practitioners (ON DELETE SET NULL)
- Shared across all users (global reference data)

### medical_specialties
**Purpose**: Lookup table of medical specialties (Cardiology, Pediatrics, etc.) referenced by practitioners. Promoted from a free-text string column to a managed entity so duplicate-casing variants can be curated.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique specialty ID |
| name | String | NOT NULL | Canonical specialty name |
| description | Text | | Short descriptive blurb |
| is_active | Boolean | NOT NULL, default TRUE | Whether the specialty appears in dropdowns |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Indexes**:
- `uq_medical_specialties_name_lower` (UNIQUE) on `lower(trim(name))` — enforces case-insensitive name uniqueness

**Relationships**:
- `practitioners`: One-to-many with Practitioner (via `specialty_id` FK, ON DELETE RESTRICT)

**Business Rules**:
- Name is required, 2–100 characters, case-insensitively unique
- Deletes are blocked (409) when any practitioner still references the row
- Any authenticated user can list active specialties and quick-create new ones via `POST /api/v1/medical-specialties/` (rate-limited); full CRUD (update, deactivate, delete) is admin-only
- Seeded with ~50 canonical specialties by migration `b4c5d6e7f8a9`

### practitioners
**Purpose**: Healthcare provider directory

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique practitioner ID |
| name | String | NOT NULL | Practitioner's name |
| specialty_id | Integer | NOT NULL, FK(medical_specialties.id), ON DELETE RESTRICT | Linked specialty |
| practice | String | | Legacy practice name (kept for migration safety) |
| practice_id | Integer | FK(practices.id), ON DELETE SET NULL | Linked practice |
| phone_number | String | | Contact phone |
| email | String | | Email address |
| website | String | | Website URL |
| rating | Float | | Rating 0.0-5.0 |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `specialty_rel`: Many-to-one with MedicalSpecialty
- `practice_rel`: Many-to-one with Practice
- `patients`: One-to-many with Patient (as PCP)
- `medications`: One-to-many with Medication
- `encounters`: One-to-many with Encounter
- `lab_results`: One-to-many with LabResult
- `immunizations`: One-to-many with Immunization
- `procedures`: One-to-many with Procedure
- `treatments`: One-to-many with Treatment
- `conditions`: One-to-many with Condition
- `vitals`: One-to-many with Vitals
- `injuries`: One-to-many with Injury
- `medical_equipment`: One-to-many with MedicalEquipment

**Indexes**:
- `idx_practitioners_practice_id` on practice_id
- `idx_practitioners_specialty_id` on specialty_id

**Business Rules**:
- Name and `specialty_id` are required
- `specialty_id` must reference an existing `medical_specialties` row
- `practice_id` links to the practices table (optional)
- The `practice` string field is a legacy field kept for backward compatibility
- `specialty` and `specialty_name` on API responses are computed from `specialty_rel.name` (the legacy `specialty` string column was dropped in migration `a3b4c5d6e7f8`)
- Shared across all users (global reference data)
- Rating optional for user feedback (0.0-5.0)

### pharmacies
**Purpose**: Pharmacy directory for medication dispensing

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique pharmacy ID |
| name | String | NOT NULL | Pharmacy name with location |
| brand | String | | Brand name (CVS, Walgreens) |
| street_address | String | | Street address |
| city | String | | City |
| state | String | | State / Province |
| zip_code | String | | Postal / ZIP code (international) |
| country | String | | Country |
| store_number | String | | Chain store number |
| phone_number | String | | Contact phone |
| fax_number | String | | Fax number |
| email | String | | Email address |
| website | String | | Website URL |
| hours | String | | Operating hours |
| drive_through | Boolean | DEFAULT FALSE | Has drive-through |
| twenty_four_hour | Boolean | DEFAULT FALSE | 24-hour service |
| specialty_services | String | | Vaccinations, MTM, etc. |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `medications`: One-to-many with Medication

**Business Rules**:
- Name required, descriptive with location
- Address components for location identification
- Shared across all users (global reference data)

### user_tags
**Purpose**: User-created tags for organization

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique tag ID |
| user_id | Integer | FK(users.id), NOT NULL | Tag owner |
| tag | String(100) | NOT NULL | Tag name |
| created_at | DateTime | NOT NULL | Tag creation timestamp |

**Relationships**:
- `user`: Many-to-one with User

**Indexes**:
- `idx_user_tags_user_id` on user_id
- `idx_user_tags_tag` on tag

**Constraints**:
- `uq_user_tag` UNIQUE on (user_id, tag)

**Business Rules**:
- Tags are user-specific (not shared)
- Tag names unique per user
- Used in JSONB tags fields across medical records

## Family History Tables

### family_members
**Purpose**: Family member records for medical history tracking

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique family member ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Associated patient |
| name | String | NOT NULL | Family member's name |
| relationship | String | NOT NULL | FamilyRelationship enum value |
| gender | String | | Gender |
| birth_year | Integer | | Year of birth |
| death_year | Integer | | Year of death if deceased |
| is_deceased | Boolean | NOT NULL, DEFAULT FALSE | Deceased status |
| notes | Text | | Additional notes |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationship Values** (FamilyRelationship enum):
- father, mother
- brother, sister
- paternal_grandfather, paternal_grandmother
- maternal_grandfather, maternal_grandmother
- uncle, aunt, cousin
- other

**Relationships**:
- `patient`: Many-to-one with Patient
- `family_conditions`: One-to-many with FamilyCondition (cascade delete)
- `shares`: One-to-many with FamilyHistoryShare (cascade delete)

**Business Rules**:
- Name and relationship required
- is_deceased flag set when death_year provided
- Cascade deletes conditions and shares when deleted

### family_conditions
**Purpose**: Medical conditions for family members

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique condition ID |
| family_member_id | Integer | FK(family_members.id), NOT NULL | Associated family member |
| condition_name | String | NOT NULL | Condition name |
| diagnosis_age | Integer | | Age when diagnosed |
| severity | String | | SeverityLevel enum value |
| status | String | | active, resolved, chronic |
| condition_type | String | | ConditionType enum value |
| notes | Text | | Additional notes |
| icd10_code | String | | ICD-10 code |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Condition Type Values** (ConditionType enum):
- cardiovascular, diabetes, cancer
- mental_health, neurological
- autoimmune, genetic
- respiratory, endocrine
- other

**Relationships**:
- `family_member`: Many-to-one with FamilyMember

**Business Rules**:
- Condition name required
- diagnosis_age helps track genetic patterns
- Cascade deletes with family member

### family_history_shares
**Purpose**: Sharing family history records between users

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique share ID |
| invitation_id | Integer | FK(invitations.id), NOT NULL | Creating invitation |
| family_member_id | Integer | FK(family_members.id), NOT NULL | Shared family member |
| shared_by_user_id | Integer | FK(users.id), NOT NULL | Sharing user |
| shared_with_user_id | Integer | FK(users.id), NOT NULL | Receiving user |
| permission_level | String | NOT NULL, DEFAULT 'view' | view (Phase 1.5) |
| is_active | Boolean | NOT NULL, DEFAULT TRUE | Active status |
| expires_at | DateTime | | Expiration timestamp |
| sharing_note | Text | | Optional sharing note |
| created_at | DateTime | NOT NULL | Share creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `invitation`: Many-to-one with Invitation
- `family_member`: Many-to-one with FamilyMember
- `shared_by`: Many-to-one with User
- `shared_with`: Many-to-one with User

**Indexes**:
- `unique_active_family_history_share_partial` UNIQUE on (family_member_id, shared_with_user_id) WHERE is_active = TRUE

**Business Rules**:
- Created from accepted invitation
- Only one active share per family_member/user pair
- Multiple inactive shares allowed (history)
- Partial unique index enforces active constraint

## File Management Tables

### entity_files
**Purpose**: Generic file management for all entity types

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique file ID |
| entity_type | String(50) | NOT NULL | Entity type identifier |
| entity_id | Integer | NOT NULL | Entity foreign key |
| file_name | String(255) | NOT NULL | Original filename |
| file_path | String(500) | NOT NULL | Server file path |
| file_type | String(100) | NOT NULL | MIME type or extension |
| file_size | Integer | | Size in bytes |
| description | Text | | Optional description |
| category | String(100) | | File category (result, report, card) |
| uploaded_at | DateTime | NOT NULL | Upload timestamp |
| storage_backend | String(20) | NOT NULL, DEFAULT 'local' | local or paperless |
| paperless_document_id | String(255) | | Paperless-ngx document ID |
| paperless_task_uuid | String(255) | | Paperless-ngx task UUID |
| paperless_sha256 | String(64) | | SHA-256 of the uploaded bytes, matched against the document checksum of Paperless-ngx 3.x when the upload's task can't be read. NULL for files uploaded before it was stored |
| paperless_md5 | String(32) | | MD5 of the uploaded bytes, matched the same way against Paperless-ngx 2.x |
| uploaded_by_user_id | Integer | FK users.id, ON DELETE SET NULL | User who uploaded or linked the file, so whose Paperless or Papra holds it. NULL when the uploader is unknown (older files with no activity-log entry) or their account was deleted |
| sync_status | String(20) | NOT NULL, DEFAULT 'synced' | Sync status |
| last_sync_at | DateTime | | Last sync timestamp |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Entity Types**:
- lab-result
- insurance
- visit
- procedure
- (extensible for future types)

**Sync Status Values**:
- synced
- pending
- processing
- failed
- missing

**Indexes**:
- `idx_entity_type_id` on (entity_type, entity_id)
- `idx_category` on category
- `idx_uploaded_at` on uploaded_at
- `idx_created_at` on created_at
- `idx_storage_backend` on storage_backend
- `idx_paperless_document_id` on paperless_document_id
- `idx_sync_status` on sync_status
- `idx_entity_files_uploaded_by_user_id` on uploaded_by_user_id

**Business Rules**:
- Supports multiple files per entity
- Paperless-ngx integration for DMS sync
- A processing Paperless upload is resolved only by its uploader, or by a user whose saved Paperless URL is the same as the uploader's; either must still be able to edit the patient. The processing poll and the sync checks only touch a file with no recorded uploader on the caller's own patients. A Paperless sync check only marks a file `missing` when the caller uploaded it, or it has no recorded uploader; another user's upload that is not found keeps its status. A file another user uploaded to a Paperless or Papra the acting user's connection cannot reach (different URL, or for Papra a different organisation) is never viewed, downloaded, exported, deleted remotely or sync-checked through that connection; deleting it removes only the MediKeep row. A saved URL counts even while the integration is off. A Paperless delete is also skipped when the acting user's instance holds a document with the file's ID under another name
- The migration that added `uploaded_by_user_id` filled it from the newest activity-log `created` entry logged since the file row was created; files with no such entry stay NULL
- Composite index on (entity_type, entity_id) for efficient queries

### patient_photos
**Purpose**: Patient profile photos (one per patient)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique photo ID |
| patient_id | Integer | FK(patients.id), NOT NULL, UNIQUE | Associated patient |
| file_name | String(255) | NOT NULL | Stored filename |
| file_path | String(500) | NOT NULL | Server file path |
| file_size | Integer | | Size in bytes |
| mime_type | String(100) | | MIME type |
| original_name | String(255) | | Original filename |
| width | Integer | | Image width in pixels |
| height | Integer | | Image height in pixels |
| uploaded_by | Integer | FK(users.id) | Uploading user |
| uploaded_at | DateTime | NOT NULL | Upload timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `patient`: One-to-one with Patient (CASCADE DELETE)
- `uploader`: Many-to-one with User

**Indexes**:
- `idx_patient_photos_patient_id` on patient_id

**Constraints**:
- `uq_patient_photo` UNIQUE on patient_id

**Business Rules**:
- One photo per patient (UNIQUE constraint)
- Cascade deletes with patient
- Automatic cleanup on replacement
- Image resized to max 1000px dimension

## Sharing & Collaboration Tables

### invitations
**Purpose**: Reusable invitation system for sharing and collaboration

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique invitation ID |
| sent_by_user_id | Integer | FK(users.id), NOT NULL | Sending user |
| sent_to_user_id | Integer | FK(users.id), NOT NULL | Receiving user |
| invitation_type | String | NOT NULL | Type of invitation |
| status | String | NOT NULL, DEFAULT 'pending' | Invitation status |
| title | String | NOT NULL | Invitation title |
| message | Text | | Custom message from sender |
| context_data | JSON | NOT NULL | Type-specific data |
| expires_at | DateTime | | Expiration timestamp |
| responded_at | DateTime | | Response timestamp |
| response_note | Text | | Response note |
| created_at | DateTime | NOT NULL | Invitation creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Invitation Types**:
- family_history_share
- patient_share
- family_join
- (extensible for future types)

**Status Values**:
- pending
- accepted
- rejected
- expired
- cancelled

**Relationships**:
- `sent_by`: Many-to-one with User
- `sent_to`: Many-to-one with User

**Business Rules**:
- No unique constraints - application logic handles duplicates
- context_data contains type-specific information (JSON)
- Flexible design supports multiple invitation types
- Status workflow: pending -> (accepted/rejected/expired/cancelled)

### patient_shares
**Purpose**: Patient record sharing between users

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique share ID |
| patient_id | Integer | FK(patients.id), NOT NULL | Shared patient |
| shared_by_user_id | Integer | FK(users.id), NOT NULL | Sharing user |
| shared_with_user_id | Integer | FK(users.id), NOT NULL | Receiving user |
| permission_level | String | NOT NULL | view, edit, full |
| custom_permissions | JSON | | Custom permission object |
| is_active | Boolean | NOT NULL, DEFAULT TRUE | Active status |
| expires_at | DateTime | | Expiration timestamp |
| invitation_id | Integer | FK(invitations.id) | Creating invitation (nullable) |
| created_at | DateTime | NOT NULL | Share creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Permission Levels**:
- view: Read-only access
- edit: Can modify records
- full: Can share and manage

**Relationships**:
- `patient`: Many-to-one with Patient
- `shared_by`: Many-to-one with User
- `shared_with`: Many-to-one with User
- `invitation`: Many-to-one with Invitation

**Constraints**:
- `unique_patient_share` UNIQUE on (patient_id, shared_with_user_id)

**Business Rules**:
- One share per patient/user pair
- invitation_id nullable for backward compatibility
- custom_permissions for granular control (future)
- is_active allows soft delete

## Notification System Tables

### notification_channels
**Purpose**: User notification channels (Discord, Email, Gotify, Webhook)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique channel ID |
| user_id | Integer | FK(users.id), NOT NULL | Channel owner |
| name | String(100) | NOT NULL | Channel display name |
| channel_type | String(20) | NOT NULL | discord, email, gotify, webhook |
| config_encrypted | Text | NOT NULL | Encrypted JSON configuration |
| is_enabled | Boolean | NOT NULL, DEFAULT TRUE | Channel enabled status |
| is_verified | Boolean | NOT NULL, DEFAULT FALSE | Verification status |
| last_test_at | DateTime | | Last test notification timestamp |
| last_test_status | String(20) | | Last test result status |
| last_used_at | DateTime | | Last successful notification |
| total_notifications_sent | Integer | NOT NULL, DEFAULT 0 | Total notifications sent |
| created_at | DateTime | NOT NULL | Channel creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Channel Types**:
- discord - Discord webhook integration
- email - Email notification
- gotify - Gotify push notification
- webhook - Generic HTTP webhook

**Relationships**:
- `user`: Many-to-one with User
- `preferences`: One-to-many with NotificationPreference (cascade delete)
- `history`: One-to-many with NotificationHistory

**Indexes**:
- `idx_notification_channels_user_id` on user_id

**Constraints**:
- `uq_user_channel_name` UNIQUE on (user_id, name)

**Business Rules**:
- Configuration stored encrypted for security
- Channel must be verified before sending notifications
- Cascade deletes with user account
- Channel name unique per user

### notification_preferences
**Purpose**: Event-channel preferences (which events go to which channels)

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique preference ID |
| user_id | Integer | FK(users.id), NOT NULL | Preference owner |
| channel_id | Integer | FK(notification_channels.id), NOT NULL | Target channel |
| event_type | String(50) | NOT NULL | Event type identifier |
| is_enabled | Boolean | NOT NULL, DEFAULT TRUE | Preference enabled status |
| remind_before_minutes | Integer | | Reminder lead time in minutes |
| created_at | DateTime | NOT NULL | Preference creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Event Types** (examples):
- backup_completed
- backup_failed
- medication_reminder
- appointment_reminder
- lab_result_ready

**Relationships**:
- `user`: Many-to-one with User
- `channel`: Many-to-one with NotificationChannel

**Indexes**:
- `idx_notification_prefs_user_id` on user_id
- `idx_notification_prefs_channel_id` on channel_id
- `idx_notification_prefs_event_type` on event_type

**Constraints**:
- `uq_user_channel_event` UNIQUE on (user_id, channel_id, event_type)

**Business Rules**:
- Each event can be sent to multiple channels
- Cascade deletes with channel
- remind_before_minutes for advance notifications

### notification_history
**Purpose**: Sent notification audit trail

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique history ID |
| user_id | Integer | FK(users.id) | Target user (SET NULL on delete) |
| channel_id | Integer | FK(notification_channels.id) | Delivery channel (SET NULL on delete) |
| event_type | String(50) | NOT NULL | Event type that triggered notification |
| event_data | JSON | | Event-specific data |
| title | String(255) | NOT NULL | Notification title |
| message_preview | String(500) | | Message preview text |
| status | String(20) | NOT NULL | pending, sent, failed |
| attempt_count | Integer | NOT NULL, DEFAULT 1 | Delivery attempts |
| error_message | Text | | Error details if failed |
| created_at | DateTime | NOT NULL | Notification creation timestamp |
| sent_at | DateTime | | Successful delivery timestamp |

**Status Values**:
- pending - Awaiting delivery
- sent - Successfully delivered
- failed - Delivery failed

**Relationships**:
- `user`: Many-to-one with User (SET NULL on delete)
- `channel`: Many-to-one with NotificationChannel (SET NULL on delete)

**Indexes**:
- `idx_notification_history_user_id` on user_id
- `idx_notification_history_status` on status
- `idx_notification_history_created_at` on created_at
- `idx_notification_history_event_type` on event_type

**Business Rules**:
- Preserves audit trail even if user/channel deleted (SET NULL)
- Tracks delivery attempts and errors for troubleshooting
- sent_at populated only on successful delivery

## Reporting Tables

### report_templates
**Purpose**: Custom report templates for reuse

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique template ID |
| user_id | Integer | FK(users.id), NOT NULL | Template owner |
| name | String(255) | NOT NULL | Template name |
| description | Text | | Template description |
| selected_records | JSONB | NOT NULL | Record selections and filters |
| report_settings | JSONB | NOT NULL, DEFAULT {} | UI preferences, sorting |
| is_public | Boolean | NOT NULL, DEFAULT FALSE | Public visibility |
| shared_with_family | Boolean | NOT NULL, DEFAULT FALSE | Family sharing |
| is_active | Boolean | NOT NULL, DEFAULT TRUE | Active status (soft delete) |
| created_at | DateTime | NOT NULL | Template creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `user`: Many-to-one with User

**Indexes**:
- `idx_report_template_user_id` on user_id
- `idx_report_template_is_active` on is_active WHERE is_active = TRUE
- `idx_report_template_shared_family` on shared_with_family WHERE shared_with_family = TRUE
- `idx_report_template_selected_records` on selected_records (GIN index)

**Constraints**:
- `unique_user_template_name` UNIQUE on (user_id, name)

**Business Rules**:
- Template names unique per user
- selected_records JSONB stores flexible configuration
- GIN index on JSONB for efficient queries
- is_active allows soft delete

### report_generation_audit
**Purpose**: Audit trail for report generation

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique audit ID |
| user_id | Integer | FK(users.id) | Generating user |
| report_type | String(50) | NOT NULL | custom_report, full_export, etc. |
| categories_included | ARRAY(Text) | | Array of category names |
| total_records | Integer | | Total records in report |
| generation_time_ms | Integer | | Generation time in ms |
| file_size_bytes | Integer | | Generated file size |
| status | String(20) | NOT NULL, DEFAULT 'success' | success, failed, timeout |
| error_details | Text | | Error details if failed |
| created_at | DateTime | NOT NULL | Audit timestamp |

**Relationships**:
- `user`: Many-to-one with User (SET NULL on delete)

**Indexes**:
- `idx_report_audit_user_created` on (user_id, created_at)
- `idx_report_audit_status` on status
- `idx_report_audit_created_at` on created_at

**Business Rules**:
- Tracks all report generation activities
- Performance metrics for monitoring
- user_id SET NULL if user deleted (preserve audit)

### import_provenance
**Purpose**: Where each imported record came from, so re-imports can tell duplicates from local edits

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique provenance ID |
| patient_id | Integer | FK(patients.id) CASCADE, NOT NULL | Patient the record belongs to |
| record_type | String | NOT NULL | Record table key (condition, allergy, ...) |
| record_id | Integer | NOT NULL | ID in that record type's table |
| source | String | NOT NULL | Importer source (fhir, ccda) |
| external_id | String | | Resource id in the source file; empty for a C-CDA visit without an id of its own |
| content_hash | String(64) | NOT NULL | sha256 of the values the last file written to the record, or a later file counted as a duplicate, gave (a visit with no storable start time or duration hashes with none, even when the row keeps a stored one) |
| import_batch_id | String(32) | NOT NULL | One id per execute call |
| imported_at | DateTime | NOT NULL | When the row was imported |

**Indexes**:
- `uq_import_provenance_record` unique on (record_type, record_id)
- `uq_import_provenance_external` unique on (patient_id, record_type, source, external_id); NULL external ids may repeat
- `idx_import_provenance_patient_hash` on (patient_id, record_type, content_hash)
- `idx_import_provenance_batch` on import_batch_id

**Business Rules**:
- A record is matched on (source, external_id) first, then on content_hash, since source ids change between exports; a visit with an id is never matched on content_hash to a same-source row with a different external_id
- A row whose current content hash differs from content_hash was edited in MediKeep and is skipped on re-import by default, except that a visit's stored `visit_time` and `duration_minutes` are each left out of the comparison when content_hash was taken from a file that gave no storable value for it
- There is no FK on record_id because it spans several tables; a provenance row whose record the user deleted is replaced on the next import that recreates that record
- Vitals keep their own `import_source` column from the CSV import

## Admin Tables

### activity_logs
**Purpose**: Centralized activity logging for audit trails

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique log entry ID |
| user_id | Integer | FK(users.id) | User who performed action |
| patient_id | Integer | FK(patients.id) | Affected patient (if applicable) |
| action | String | NOT NULL | Action type (created, updated, deleted, viewed, etc.) |
| entity_type | String | NOT NULL | Type of entity affected |
| entity_id | Integer | | ID of affected record |
| description | Text | NOT NULL | Human-readable description |
| event_metadata | JSON | | Additional context (changes, etc.) |
| timestamp | DateTime | NOT NULL | When action occurred |
| ip_address | String | | Client IP address |
| user_agent | String | | Client user agent |

**Action Types**:
- created, updated, deleted, viewed
- uploaded, downloaded
- login, login_failed, logout
- two_factor_enabled, two_factor_disabled, two_factor_reset, backup_codes_regenerated,
  sessions_revoked, sign_in_lockout_cleared

A `login_failed` row keeps `{"reason", "method"}` in `event_metadata`; for an unknown
username `user_id` is null and the typed name is not stored.
- activated, deactivated, completed, cancelled
- backup_created, maintenance_started, maintenance_completed

**Entity Types**:
- user, patient, practitioner, practice
- medication, lab_result, lab_result_file, lab_test_component
- condition, treatment, immunization, allergy, procedure, encounter
- emergency_contact, pharmacy, family_member, insurance, family_condition
- vitals, symptom, injury, injury_type
- entity_file, system, backup

**Relationships**:
- `user`: Many-to-one with User
- `patient`: Many-to-one with Patient

**Indexes**:
- `idx_activity_user_timestamp` on (user_id, timestamp)
- `idx_activity_patient_timestamp` on (patient_id, timestamp)
- `idx_activity_entity` on (entity_type, entity_id)
- `idx_activity_timestamp` on timestamp
- `idx_activity_action` on action

**Business Rules**:
- Logs all critical user actions
- Maintains audit trail for compliance
- event_metadata stores additional context as JSON
- Preserves logs even if user/patient deleted

### backup_records
**Purpose**: Backup operation tracking and management

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique backup ID |
| backup_type | String | NOT NULL | full, database, files |
| status | String | NOT NULL | created, failed, verified |
| file_path | String | NOT NULL | Backup file path |
| created_at | DateTime | NOT NULL | Backup creation timestamp |
| size_bytes | Integer | | Backup file size |
| description | Text | | Optional description |
| compression_used | Boolean | NOT NULL, DEFAULT FALSE | Compression flag |
| checksum | String | | File checksum for integrity |

**Business Rules**:
- Tracks all backup operations
- checksum for integrity verification
- Retention policy managed by admin scripts

## System Tables

### system_settings
**Purpose**: System-wide key-value configuration store

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| key | String(100) | PRIMARY KEY | Setting key name |
| value | Text | | Setting value |
| created_at | DateTime | NOT NULL | Setting creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Example Keys**:
- `test_library_version` - Version of standardized test library
- `canonical_name_migration_complete` - Migration status flag
- `last_sync_timestamp` - Last synchronization time
- Feature flags and configuration values

**Business Rules**:
- Key is the primary key (no auto-increment ID)
- Value stored as text, application interprets type
- Used for feature flags, migration status, library versions

### standardized_tests
**Purpose**: LOINC test definitions for autocomplete and validation

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique test definition ID |
| loinc_code | String(20) | UNIQUE | LOINC code identifier |
| test_name | String(255) | NOT NULL | Full test name |
| short_name | String(100) | | Abbreviated name |
| default_unit | String(50) | | Default unit of measurement |
| category | String(50) | | Test category |
| common_names | JSON | | Alternative test names |
| is_common | Boolean | NOT NULL, DEFAULT FALSE | Commonly used test flag |
| system | String(100) | | Body system/specimen |
| loinc_class | String(100) | | LOINC classification |
| display_order | Integer | | Sort order for display |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- Referenced by LabTestComponent.canonical_test_name for trending

**Indexes**:
- `idx_standardized_tests_loinc_code` on loinc_code (UNIQUE)
- `idx_standardized_tests_test_name` on test_name
- `idx_standardized_tests_category` on category
- `idx_standardized_tests_is_common` on is_common
- `idx_standardized_tests_short_name` on short_name

**Business Rules**:
- LOINC codes provide standardized test identification
- Used for autocomplete in lab test component entry
- is_common flag prioritizes frequently used tests
- Enables consistent trending across different lab results

### standardized_vaccines
**Purpose**: WHO PreQualVaccineType vaccine definitions plus curated additions (Tdap booster, Shingles/RZV, MMRV, Twinrix, etc.) for autocomplete on the Immunization form. Free-text `vaccine_name` on immunization records is still accepted for entries not in this catalog.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique vaccine definition ID |
| who_code | String(100) | UNIQUE, NULLABLE | WHO PCMT PreQualVaccineType code (null for curated additions outside the WHO list) |
| vaccine_name | String(255) | NOT NULL | Full vaccine name |
| short_name | String(100) | | Abbreviation / display short name (e.g., "MMR", "DTaP") |
| category | String(50) | | Viral, Bacterial, Combined, Toxoid, Parasitic, Other |
| common_names | JSON | | Brand and alternative names for fuzzy search |
| is_combined | Boolean | NOT NULL, DEFAULT FALSE | Multi-component formulation flag |
| components | JSON | | Component list when is_combined (e.g., ["Measles","Mumps","Rubella"]) |
| disease_keys | JSON | | Canonical disease names this vaccine covers (e.g., ["Diphtheria","Tetanus","Pertussis"]); grouping key for the immunization-history "By Disease" view |
| default_manufacturer | String(100) | | Optional manufacturer hint |
| is_common | Boolean | NOT NULL, DEFAULT FALSE | Boost in search ranking; surfaces in default suggestions |
| display_order | Integer | | Sort order for the common subset |
| created_at | DateTime | NOT NULL | Record creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `immunizations`: One-to-many with Immunization via `immunizations.standardized_vaccine_id` (ON DELETE SET NULL). The link is optional — `immunizations.vaccine_name` remains free-text so entries not in this catalog are still permitted.

**Indexes**:
- `idx_standardized_vaccines_who_code` on who_code (UNIQUE)
- `idx_standardized_vaccines_vaccine_name` on vaccine_name
- `idx_standardized_vaccines_short_name` on short_name
- `idx_standardized_vaccines_category` on category
- `idx_standardized_vaccines_is_common` on is_common
- `idx_standardized_vaccines_is_combined` on is_combined

**Business Rules**:
- `shared/data/vaccine_library.json` is the live source of truth, not a one-time seed. `sync_vaccine_library()` (`app/services/vaccine_library_sync.py`) upserts every row from the JSON into this table on every application startup (see `run_startup_data_migrations()` in `app/core/database/migrations.py`), matched by `who_code` when present, otherwise a case-insensitive `vaccine_name` match. Adding or editing a vaccine only requires editing the JSON — no Alembic migration needed, and already-deployed databases pick up the change on next boot. Rows are never deleted by the sync, even if removed from the JSON (a warning is logged instead), since `immunizations.standardized_vaccine_id` may reference them. There is no user-writable API for this table (`app/api/v1/endpoints/standardized_vaccine.py` is GET-only), so the sync safely overwrites drifted fields on existing rows.
- Historical exception: rows added to the JSON between the initial table migration (`c1d2e3f4a5b6`) and the introduction of `sync_vaccine_library()` never reached already-migrated databases, since only that one migration ever inserted rows. A one-time catch-up migration (`a5b6c7d8e9f0`) backfilled that gap; it is not re-run and should not be used as a model for future vaccine additions — edit the JSON only.
- Migration downgrade of the table-creation migration is destructive: it drops the table entirely (along with any post-seed edits or custom rows). The next `alembic upgrade head` recreates the table AND repopulates it immediately — `c1d2e3f4a5b6`'s own `upgrade()` still does its original `bulk_insert` synchronously as part of that upgrade. `sync_vaccine_library()` isn't what fills the table in this case; it just confirms everything already matches on the next app startup.
- `is_common` flag prioritizes frequently administered vaccines in autocomplete defaults.
- `is_combined` + `components` powers the "combined vaccine" hint on the form selector.
- WHO codes are unique but nullable to allow curated entries (e.g., Tdap Adult Booster) not yet in the WHO catalog.

## Junction Tables

### lab_result_conditions
**Purpose**: Many-to-many relationship between lab results and conditions

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| lab_result_id | Integer | FK(lab_results.id), NOT NULL | Associated lab result |
| condition_id | Integer | FK(conditions.id), NOT NULL | Associated condition |
| purpose | String(50) | | Why the lab result is linked (one of `LAB_RESULT_LINK_PURPOSES`) |
| relevance_note | String | | How lab relates to condition |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `lab_result`: Many-to-one with LabResult
- `condition`: Many-to-one with Condition

**Business Rules**:
- Links lab results to related conditions
- relevance_note provides clinical context
- Cascade deletes with either parent

### lab_result_medications
**Purpose**: Many-to-many relationship between lab results and medications

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| lab_result_id | Integer | FK(lab_results.id), ON DELETE CASCADE, NOT NULL | Associated lab result |
| medication_id | Integer | FK(medications.id), ON DELETE CASCADE, NOT NULL | Associated medication |
| relevance_note | String | | How lab relates to medication |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `lab_result`: Many-to-one with LabResult
- `medication`: Many-to-one with Medication

**Indexes**:
- `idx_lab_result_medication_lab_result_id` on lab_result_id
- `idx_lab_result_medication_medication_id` on medication_id

**Constraints**:
- `uq_lab_result_medication` UNIQUE on (lab_result_id, medication_id)

**Business Rules**:
- Links lab results to related medications (e.g. labs ordered to monitor a medication)
- relevance_note provides clinical context
- Cascade deletes with either parent
- Only one relationship per lab_result/medication pair

### lab_result_procedures
**Purpose**: Many-to-many relationship between lab results and procedures

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| lab_result_id | Integer | FK(lab_results.id), ON DELETE CASCADE, NOT NULL | Associated lab result |
| procedure_id | Integer | FK(procedures.id), ON DELETE CASCADE, NOT NULL | Associated procedure |
| purpose | String(50) | | Why the lab result is linked (one of `LAB_RESULT_LINK_PURPOSES`) |
| relevance_note | String | | How lab relates to procedure |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `lab_result`: Many-to-one with LabResult
- `procedure`: Many-to-one with Procedure

**Indexes**:
- `idx_lab_result_procedure_lab_result_id` on lab_result_id
- `idx_lab_result_procedure_procedure_id` on procedure_id

**Constraints**:
- `uq_lab_result_procedure` UNIQUE on (lab_result_id, procedure_id)

**Business Rules**:
- Links lab results to related procedures (e.g. pre/post-operative labs)
- relevance_note provides clinical context
- Cascade deletes with either parent
- Only one relationship per lab_result/procedure pair

### condition_medications
**Purpose**: Many-to-many relationship between conditions and medications

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| condition_id | Integer | FK(conditions.id), NOT NULL | Associated condition |
| medication_id | Integer | FK(medications.id), NOT NULL | Associated medication |
| relevance_note | String | | How medication relates to condition |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `condition`: Many-to-one with Condition
- `medication`: Many-to-one with Medication

**Business Rules**:
- Links medications to conditions they treat
- relevance_note provides clinical context (e.g., "Primary treatment")
- Cascade deletes with either parent

### treatment_medications
**Purpose**: Many-to-many relationship between treatments and medications, with optional treatment-specific overrides

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| medication_id | Integer | FK(medications.id), NOT NULL | Associated medication |
| specific_dosage | String | | Treatment-specific dosage override |
| specific_frequency | String | | Treatment-specific frequency override |
| specific_duration | String | | Treatment-specific duration |
| timing_instructions | String | | When/how to take medication |
| relevance_note | String | | Clinical context for this relationship |
| specific_prescriber_id | Integer | FK(practitioners.id), ON DELETE SET NULL | Treatment-specific prescriber override |
| specific_pharmacy_id | Integer | FK(pharmacies.id), ON DELETE SET NULL | Treatment-specific pharmacy override |
| specific_start_date | Date | | Treatment-specific start date override |
| specific_end_date | Date | | Treatment-specific end date override |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `treatment`: Many-to-one with Treatment
- `medication`: Many-to-one with Medication
- `specific_prescriber`: Many-to-one with Practitioner
- `specific_pharmacy`: Many-to-one with Pharmacy

**Indexes**:
- `idx_treatment_medication_treatment_id` on treatment_id
- `idx_treatment_medication_medication_id` on medication_id
- `idx_treatment_medication_prescriber_id` on specific_prescriber_id
- `idx_treatment_medication_pharmacy_id` on specific_pharmacy_id

**Constraints**:
- `uq_treatment_medication` UNIQUE on (treatment_id, medication_id)

**Business Rules**:
- Links medications to treatment plans
- Override fields (`specific_*`) are optional; when null, the API computes effective values by falling back to the base medication's corresponding field
- `specific_end_date` must be on or after `specific_start_date` if both are set
- Smart end date logic: if `specific_start_date` is set but `specific_end_date` is not, and the medication's `effective_period_end` is before the overridden start, the effective end date is returned as null (ongoing)
- Cascade deletes with either parent
- Only one relationship per treatment/medication pair

### encounter_lab_results
**Purpose**: Many-to-many relationship between encounters and lab results

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| encounter_id | Integer | FK(encounters.id), NOT NULL | Associated encounter |
| lab_result_id | Integer | FK(lab_results.id), NOT NULL | Associated lab result |
| purpose | String | | ordered_during, results_reviewed, follow_up_for, reference, other |
| relevance_note | String | | Clinical context for this relationship |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `encounter`: Many-to-one with Encounter
- `lab_result`: Many-to-one with LabResult

**Indexes**:
- `idx_encounter_lab_result_encounter_id` on encounter_id
- `idx_encounter_lab_result_lab_result_id` on lab_result_id

**Constraints**:
- `uq_encounter_lab_result` UNIQUE on (encounter_id, lab_result_id)

**Business Rules**:
- Links lab results to the encounters where they were ordered or reviewed
- purpose field categorizes the nature of the relationship
- relevance_note provides additional clinical context
- Cascade deletes with either parent
- Only one relationship per encounter/lab_result pair

### encounter_procedures, encounter_symptoms, encounter_injuries, encounter_medications, encounter_conditions, encounter_imaging_studies
**Purpose**: Many-to-many relationships between encounters (visits) and procedures, symptoms, injuries, medications, conditions and imaging studies. The six tables share one shape (`EncounterLinkMixin` in `app/models/associations.py`); only the linked-record column differs.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| encounter_id | Integer | FK(encounters.id) ON DELETE CASCADE, NOT NULL | Associated encounter |
| procedure_id / symptom_id / injury_id / medication_id / condition_id / imaging_study_id | Integer | FK(<record table>.id) ON DELETE CASCADE, NOT NULL | Associated record (one column per table) |
| relevance_note | String | | Optional note for this link (max 500 characters via the API) |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Indexes** (`<key>` is procedure, symptom, injury, medication, condition or imaging_study):
- `idx_encounter_<key>_encounter_id` on encounter_id
- `idx_encounter_<key>_<key>_id` on the record column

**Constraints**:
- `uq_encounter_<key>` UNIQUE on (encounter_id, record column)

**Business Rules**:
- The encounter and the linked record must belong to the same patient
- Cascade deletes with either parent; deleting a link never deletes the record or the visit
- Only one link per encounter/record pair
- Created by migration `7c1e4a9b2d35` (`encounter_imaging_studies` by `16d3c7fd61b7`); see `docs/developer-guide/encounter-links.md` for the API

### treatment_encounters
**Purpose**: Many-to-many relationship between treatments and encounters

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| encounter_id | Integer | FK(encounters.id), NOT NULL | Associated encounter |
| relevance_note | String | | Clinical context for this relationship |
| visit_label | String | | Visit type: initial, follow_up, review, final |
| visit_sequence | Integer | | Order of visits: 1, 2, 3... |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `treatment`: Many-to-one with Treatment
- `encounter`: Many-to-one with Encounter

**Indexes**:
- `idx_treatment_encounter_treatment_id` on treatment_id
- `idx_treatment_encounter_encounter_id` on encounter_id

**Constraints**:
- `uq_treatment_encounter` UNIQUE on (treatment_id, encounter_id)

### treatment_lab_results
**Purpose**: Many-to-many relationship between treatments and lab results

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| lab_result_id | Integer | FK(lab_results.id), NOT NULL | Associated lab result |
| relevance_note | String | | Clinical context for this relationship |
| purpose | String | | baseline, monitoring, outcome, safety |
| expected_frequency | String | | e.g., "Monthly", "Every 3 months" |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `treatment`: Many-to-one with Treatment
- `lab_result`: Many-to-one with LabResult

**Indexes**:
- `idx_treatment_lab_result_treatment_id` on treatment_id
- `idx_treatment_lab_result_lab_result_id` on lab_result_id

**Constraints**:
- `uq_treatment_lab_result` UNIQUE on (treatment_id, lab_result_id)

**Note**: Accessible via both the treatment-side (`/treatments/{treatment_id}/lab-results`) and lab-result-side (`/lab-results/{lab_result_id}/treatments`) endpoints — both operate on this same table.

### treatment_equipment
**Purpose**: Many-to-many relationship between treatments and medical equipment

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| equipment_id | Integer | FK(medical_equipment.id), NOT NULL | Associated equipment |
| relevance_note | String | | Clinical context for this relationship |
| usage_frequency | String | | e.g., "Nightly", "As needed" |
| specific_settings | String | | e.g., "Pressure: 10 cmH2O" |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `treatment`: Many-to-one with Treatment
- `equipment`: Many-to-one with MedicalEquipment

**Indexes**:
- `idx_treatment_equipment_treatment_id` on treatment_id
- `idx_treatment_equipment_equipment_id` on equipment_id

**Constraints**:
- `uq_treatment_equipment` UNIQUE on (treatment_id, equipment_id)

### symptom_conditions
**Purpose**: Many-to-many relationship between symptoms and conditions

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| symptom_id | Integer | FK(symptoms.id), NOT NULL | Associated symptom |
| condition_id | Integer | FK(conditions.id), NOT NULL | Associated condition |
| relevance_note | String | | How symptom relates to condition |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `symptom`: Many-to-one with Symptom
- `condition`: Many-to-one with Condition

**Indexes**:
- `idx_symptom_condition_symptom_id` on symptom_id
- `idx_symptom_condition_condition_id` on condition_id

**Constraints**:
- `uq_symptom_condition` UNIQUE on (symptom_id, condition_id)

**Business Rules**:
- Links symptoms to related conditions
- Cascade deletes with either parent
- Only one relationship per symptom/condition pair

### symptom_medications
**Purpose**: Many-to-many relationship between symptoms and medications

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| symptom_id | Integer | FK(symptoms.id), NOT NULL | Associated symptom |
| medication_id | Integer | FK(medications.id), NOT NULL | Associated medication |
| relationship_type | String | NOT NULL, DEFAULT 'related_to' | side_effect, helped_by, related_to |
| relevance_note | String | | How medication relates to symptom |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationship Types**:
- side_effect - Medication may cause this symptom
- helped_by - Medication helps relieve this symptom
- related_to - General relationship

**Relationships**:
- `symptom`: Many-to-one with Symptom
- `medication`: Many-to-one with Medication

**Indexes**:
- `idx_symptom_medication_symptom_id` on symptom_id
- `idx_symptom_medication_medication_id` on medication_id

**Constraints**:
- `uq_symptom_medication` UNIQUE on (symptom_id, medication_id)

**Business Rules**:
- Tracks whether medication causes, helps, or is related to symptom
- Cascade deletes with either parent
- Only one relationship per symptom/medication pair

### symptom_treatments
**Purpose**: Many-to-many relationship between symptoms and treatments

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| symptom_id | Integer | FK(symptoms.id), NOT NULL | Associated symptom |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| relevance_note | String | | How treatment relates to symptom |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `symptom`: Many-to-one with Symptom
- `treatment`: Many-to-one with Treatment

**Indexes**:
- `idx_symptom_treatment_symptom_id` on symptom_id
- `idx_symptom_treatment_treatment_id` on treatment_id

**Constraints**:
- `uq_symptom_treatment` UNIQUE on (symptom_id, treatment_id)

**Business Rules**:
- Links symptoms to treatments addressing them
- Cascade deletes with either parent
- Only one relationship per symptom/treatment pair

### injury_medications
**Purpose**: Many-to-many relationship between injuries and medications

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| injury_id | Integer | FK(injuries.id), NOT NULL | Associated injury |
| medication_id | Integer | FK(medications.id), NOT NULL | Associated medication |
| relevance_note | String | | How medication relates to injury |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `injury`: Many-to-one with Injury
- `medication`: Many-to-one with Medication

**Indexes**:
- `idx_injury_medication_injury_id` on injury_id
- `idx_injury_medication_medication_id` on medication_id

**Constraints**:
- `uq_injury_medication` UNIQUE on (injury_id, medication_id)

**Business Rules**:
- Links medications used to treat injuries
- Cascade deletes with either parent
- Only one relationship per injury/medication pair

### injury_conditions
**Purpose**: Many-to-many relationship between injuries and conditions

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| injury_id | Integer | FK(injuries.id), NOT NULL | Associated injury |
| condition_id | Integer | FK(conditions.id), NOT NULL | Associated condition |
| relevance_note | String | | How condition relates to injury |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `injury`: Many-to-one with Injury
- `condition`: Many-to-one with Condition

**Indexes**:
- `idx_injury_condition_injury_id` on injury_id
- `idx_injury_condition_condition_id` on condition_id

**Constraints**:
- `uq_injury_condition` UNIQUE on (injury_id, condition_id)

**Business Rules**:
- Links conditions that resulted from or are related to injuries
- Cascade deletes with either parent
- Only one relationship per injury/condition pair

### injury_treatments
**Purpose**: Many-to-many relationship between injuries and treatments

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| injury_id | Integer | FK(injuries.id), NOT NULL | Associated injury |
| treatment_id | Integer | FK(treatments.id), NOT NULL | Associated treatment |
| relevance_note | String | | How treatment relates to injury |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `injury`: Many-to-one with Injury
- `treatment`: Many-to-one with Treatment

**Indexes**:
- `idx_injury_treatment_injury_id` on injury_id
- `idx_injury_treatment_treatment_id` on treatment_id

**Constraints**:
- `uq_injury_treatment` UNIQUE on (injury_id, treatment_id)

**Business Rules**:
- Links treatments used for injury recovery
- Cascade deletes with either parent
- Only one relationship per injury/treatment pair

### injury_procedures
**Purpose**: Many-to-many relationship between injuries and procedures

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | Integer | PRIMARY KEY | Unique relationship ID |
| injury_id | Integer | FK(injuries.id), NOT NULL | Associated injury |
| procedure_id | Integer | FK(procedures.id), NOT NULL | Associated procedure |
| relevance_note | String | | How procedure relates to injury |
| created_at | DateTime | NOT NULL | Relationship creation timestamp |
| updated_at | DateTime | NOT NULL | Last modification timestamp |

**Relationships**:
- `injury`: Many-to-one with Injury
- `procedure`: Many-to-one with Procedure

**Indexes**:
- `idx_injury_procedure_injury_id` on injury_id
- `idx_injury_procedure_procedure_id` on procedure_id

**Constraints**:
- `uq_injury_procedure` UNIQUE on (injury_id, procedure_id)

**Business Rules**:
- Links procedures performed to treat injuries
- Cascade deletes with either parent
- Only one relationship per injury/procedure pair

## Data Types Reference

### SQLAlchemy Types Used

| SQLAlchemy Type | PostgreSQL Type | Description | Example Usage |
|-----------------|-----------------|-------------|---------------|
| Integer | INTEGER | 32-bit integer | Primary keys, counts |
| String | VARCHAR | Variable-length string | Names, codes |
| String(N) | VARCHAR(N) | String with max length | String(255) for long text |
| Text | TEXT | Unlimited text | Notes, descriptions |
| Float | DOUBLE PRECISION | Floating-point number | Height, weight, ratings |
| Boolean | BOOLEAN | True/false value | Flags, status indicators |
| Date | DATE | Date without time | Birth dates, event dates |
| DateTime | TIMESTAMP | Date and time | Timestamps, audit fields |
| JSON | JSON | JSON data | Metadata, simple objects |
| JSONB | JSONB | Binary JSON (indexed) | Tags, complex config |
| ARRAY(Text) | TEXT[] | Array of text | Categories list |

### Custom Types

**JSONB for Tags**:
- Stored as PostgreSQL JSONB (binary JSON)
- Allows indexing and efficient querying
- Used in: medications, conditions, lab_results, encounters, immunizations, procedures, treatments, allergies
- Default value: `[]` (empty array)

**Enum Values**:
- Stored as String in database
- Validated by Python enums in `app/models/enums.py`
- Ensures consistency across application

### Timezone Handling

- Date-time columns use `UtcDateTime` (`app/models/types.py`), never plain `DateTime`. They are
  `TIMESTAMP WITHOUT TIME ZONE` holding UTC, and are read back as aware UTC values, so API
  responses carry a zone. An aware value is converted to UTC when written; a naive one is taken
  to be UTC.
- PostgreSQL sessions are set to `TimeZone=UTC`, so `now()` defaults and type casts agree with
  the values the application writes.
- A calendar date for a stored instant is taken in the facility time zone (`TZ`):
  `facility_date()` and `facility_day_start_utc()` on the server, `timezoneService.getDateKey()`
  and `getTodayKey()` in the web app. Date-only columns have no time zone.
- Times read from device files (Dexcom CSV) have no zone and are read in the facility time zone.
- Rules for writing code that handles times: [Dates and Times](05-contributing.md#dates-and-times)
- Helper function: `get_utc_now()` returns current UTC time
- Replaces deprecated `datetime.utcnow()`

```python
def get_utc_now():
    """Get the current UTC datetime with timezone awareness."""
    return datetime.now(timezone.utc)
```

## Indexes & Performance

### Index Strategy

1. **Foreign Key Indexes**: All foreign keys indexed for join performance
2. **Composite Indexes**: For common query patterns (patient_id + status)
3. **JSONB Indexes**: GIN indexes on JSONB columns for containment queries
4. **Partial Indexes**: For conditional uniqueness (active shares only)
5. **Text Indexes**: On searchable text fields (test_name, abbreviation)

### Primary Indexes by Table

**Users**:
- `idx_users_email` on email

**Patients**:
- `idx_patients_owner_user_id` on owner_user_id

**Medications**:
- `idx_medications_patient_id` on patient_id
- `idx_medications_patient_status` on (patient_id, status)

**Conditions**:
- `idx_conditions_patient_id` on patient_id
- `idx_conditions_patient_status` on (patient_id, status)

**Lab Results**:
- `idx_lab_results_patient_id` on patient_id
- `idx_lab_results_patient_date` on (patient_id, completed_date)

**Lab Test Components**:
- `idx_lab_test_components_lab_result_id` on lab_result_id
- `idx_lab_test_components_status` on status
- `idx_lab_test_components_category` on category
- `ix_lab_test_components_canonical_test_name` on canonical_test_name
- `idx_lab_test_components_lab_result_status` on (lab_result_id, status)
- `idx_lab_test_components_lab_result_category` on (lab_result_id, category)
- `idx_lab_test_components_test_name_text` on test_name
- `idx_lab_test_components_abbreviation_text` on abbreviation

**Encounters**:
- `idx_encounters_patient_id` on patient_id

**Immunizations**:
- `idx_immunizations_patient_id` on patient_id
- `idx_immunizations_standardized_vaccine_id` on standardized_vaccine_id

**Procedures**:
- `idx_procedures_patient_id` on patient_id

**Allergies**:
- `idx_allergies_patient_id` on patient_id

**Vitals**:
- `idx_vitals_patient_id` on patient_id
- `idx_vitals_blood_donation_id` on blood_donation_id (unique)

**Entity Files**:
- `idx_entity_type_id` on (entity_type, entity_id)
- `idx_category` on category
- `idx_uploaded_at` on uploaded_at
- `idx_created_at` on created_at
- `idx_storage_backend` on storage_backend
- `idx_paperless_document_id` on paperless_document_id
- `idx_sync_status` on sync_status

**Patient Photos**:
- `idx_patient_photos_patient_id` on patient_id

**User Tags**:
- `idx_user_tags_user_id` on user_id
- `idx_user_tags_tag` on tag

**Report Templates**:
- `idx_report_template_user_id` on user_id
- `idx_report_template_is_active` on is_active (partial)
- `idx_report_template_shared_family` on shared_with_family (partial)
- `idx_report_template_selected_records` on selected_records (GIN)

**Report Audit**:
- `idx_report_audit_user_created` on (user_id, created_at)
- `idx_report_audit_status` on status
- `idx_report_audit_created_at` on created_at

**Family History Shares**:
- `unique_active_family_history_share_partial` UNIQUE on (family_member_id, shared_with_user_id) WHERE is_active = TRUE

**Symptoms**:
- `idx_symptoms_patient_id` on patient_id
- `idx_symptoms_patient_name` on (patient_id, symptom_name)
- `idx_symptoms_status` on status
- `idx_symptoms_is_chronic` on is_chronic

**Symptom Occurrences**:
- `idx_symptom_occ_symptom_id` on symptom_id
- `idx_symptom_occ_date` on occurrence_date
- `idx_symptom_occ_severity` on severity
- `idx_symptom_occ_symptom_date` on (symptom_id, occurrence_date)

**Injury Types**:
- `idx_injury_types_name` on name
- `idx_injury_types_is_system` on is_system

**Injuries**:
- `idx_injuries_patient_id` on patient_id
- `idx_injuries_patient_status` on (patient_id, status)
- `idx_injuries_injury_type` on injury_type_id
- `idx_injuries_date` on date_of_injury

**Notification Channels**:
- `idx_notification_channels_user_id` on user_id

**Notification Preferences**:
- `idx_notification_prefs_user_id` on user_id
- `idx_notification_prefs_channel_id` on channel_id
- `idx_notification_prefs_event_type` on event_type

**Notification History**:
- `idx_notification_history_user_id` on user_id
- `idx_notification_history_status` on status
- `idx_notification_history_created_at` on created_at
- `idx_notification_history_event_type` on event_type

**Activity Logs**:
- `idx_activity_user_timestamp` on (user_id, timestamp)
- `idx_activity_patient_timestamp` on (patient_id, timestamp)
- `idx_activity_entity` on (entity_type, entity_id)
- `idx_activity_timestamp` on timestamp
- `idx_activity_action` on action

**Standardized Tests**:
- `idx_standardized_tests_loinc_code` on loinc_code (UNIQUE)
- `idx_standardized_tests_test_name` on test_name
- `idx_standardized_tests_category` on category
- `idx_standardized_tests_is_common` on is_common
- `idx_standardized_tests_short_name` on short_name

**Standardized Vaccines**:
- `idx_standardized_vaccines_who_code` on who_code (UNIQUE)
- `idx_standardized_vaccines_vaccine_name` on vaccine_name
- `idx_standardized_vaccines_short_name` on short_name
- `idx_standardized_vaccines_category` on category
- `idx_standardized_vaccines_is_common` on is_common
- `idx_standardized_vaccines_is_combined` on is_combined

### Query Performance Recommendations

1. **Always filter by patient_id first** for patient-specific queries
2. **Use composite indexes** for status + patient_id queries
3. **Leverage JSONB operators** for tag searching with GIN indexes
4. **Use partial indexes** for soft-delete patterns (is_active = TRUE)
5. **Avoid N+1 queries** with proper eager loading (joinedload, selectinload)

### Example Optimized Queries

```python
# Good: Uses composite index
active_meds = session.query(Medication)\
    .filter(Medication.patient_id == patient_id)\
    .filter(Medication.status == 'active')\
    .all()

# Good: Uses JSONB GIN index
tagged_items = session.query(Medication)\
    .filter(Medication.tags.contains(['diabetes']))\
    .all()

# Good: Eager loading to avoid N+1
lab_results = session.query(LabResult)\
    .options(joinedload(LabResult.test_components))\
    .filter(LabResult.patient_id == patient_id)\
    .all()
```

## Constraints

### Primary Key Constraints
- All tables have auto-incrementing Integer primary key named `id`
- No composite primary keys in current schema

### Foreign Key Constraints

**CASCADE DELETE**:
- Patient → All medical records (medications, conditions, lab_results, symptoms, injuries, etc.)
- User → UserPreferences, NotificationChannels
- LabResult → LabResultFile, LabTestComponent, LabResultCondition
- Condition → ConditionMedication, LabResultCondition, SymptomCondition, InjuryCondition
- Medication → SymptomMedication, InjuryMedication
- Treatment → SymptomTreatment, InjuryTreatment
- Procedure → InjuryProcedure
- Symptom → SymptomOccurrence, SymptomCondition, SymptomMedication, SymptomTreatment
- Injury → InjuryMedication, InjuryCondition, InjuryTreatment, InjuryProcedure
- FamilyMember → FamilyCondition, FamilyHistoryShare
- PatientPhoto → Patient (ON DELETE CASCADE)
- NotificationChannel → NotificationPreference

**SET NULL**:
- ReportGenerationAudit.user_id (preserve audit if user deleted)
- NotificationHistory.user_id (preserve history if user deleted)
- NotificationHistory.channel_id (preserve history if channel deleted)

**RESTRICT** (default):
- Most FK constraints prevent deletion if referenced

### Unique Constraints

| Table | Columns | Constraint Name |
|-------|---------|-----------------|
| users | username | Built-in UNIQUE |
| users | email | Built-in UNIQUE |
| users | external_id | Built-in UNIQUE |
| user_preferences | user_id | Built-in UNIQUE |
| patient_shares | (patient_id, shared_with_user_id) | unique_patient_share |
| patient_photos | patient_id | uq_patient_photo |
| user_tags | (user_id, tag) | uq_user_tag |
| report_templates | (user_id, name) | unique_user_template_name |
| family_history_shares | (family_member_id, shared_with_user_id) WHERE is_active | unique_active_family_history_share_partial |
| injury_types | name | Built-in UNIQUE |
| notification_channels | (user_id, name) | uq_user_channel_name |
| notification_preferences | (user_id, channel_id, event_type) | uq_user_channel_event |
| symptom_conditions | (symptom_id, condition_id) | uq_symptom_condition |
| symptom_medications | (symptom_id, medication_id) | uq_symptom_medication |
| symptom_treatments | (symptom_id, treatment_id) | uq_symptom_treatment |
| injury_medications | (injury_id, medication_id) | uq_injury_medication |
| injury_conditions | (injury_id, condition_id) | uq_injury_condition |
| injury_treatments | (injury_id, treatment_id) | uq_injury_treatment |
| injury_procedures | (injury_id, procedure_id) | uq_injury_procedure |
| standardized_tests | loinc_code | Built-in UNIQUE |
| standardized_vaccines | who_code | idx_standardized_vaccines_who_code |

### Check Constraints

- **Implicit**: NOT NULL constraints on required fields
- **Future**: Could add check constraints for:
  - Valid email format
  - Positive numeric values (height, weight)
  - Date range validations (end_date >= start_date)

## Migration Strategy

### Alembic Configuration

**Location**: `alembic/migrations/`
**Config**: `alembic.ini`
**Environment**: `alembic/migrations/env.py`

### Migration File Template

```python
"""Description of migration

Revision ID: xxxxx
Revises: yyyyy
Create Date: 2024-01-01 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = 'xxxxx'
down_revision = 'yyyyy'
branch_labels = None
depends_on = None

def upgrade():
    # Forward migration
    op.create_table(
        'table_name',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_table_name_field', 'table_name', ['field'])

def downgrade():
    # Rollback migration
    op.drop_index('idx_table_name_field', 'table_name')
    op.drop_table('table_name')
```

### Creating Migrations

```bash
# Auto-generate migration from model changes
.venv/Scripts/python.exe -m alembic revision --autogenerate -m "description"

# Create blank migration for data changes
.venv/Scripts/python.exe -m alembic revision -m "description"
```

### Applying Migrations

```bash
# Upgrade to latest version
.venv/Scripts/python.exe -m alembic upgrade head

# Upgrade one version
.venv/Scripts/python.exe -m alembic upgrade +1

# Downgrade one version
.venv/Scripts/python.exe -m alembic downgrade -1

# View current version
.venv/Scripts/python.exe -m alembic current

# View migration history
.venv/Scripts/python.exe -m alembic history
```

### Migration Best Practices

1. **Always Reversible**: Every upgrade() must have corresponding downgrade()
2. **Test Rollback**: Test downgrade before deploying to production
3. **Data Migrations**: Use separate migrations for schema vs. data changes
4. **No Direct Model Changes**: Migrations should be self-contained
5. **Batch Operations**: Use batch_alter_table for SQLite compatibility
6. **Index Creation**: Create indexes in same migration as table
7. **Foreign Keys**: Add FKs after both tables exist

### Example: Adding Column Migration

```python
def upgrade():
    op.add_column('patients',
        sa.Column('new_field', sa.String(100), nullable=True)
    )
    op.create_index('idx_patients_new_field', 'patients', ['new_field'])

def downgrade():
    op.drop_index('idx_patients_new_field', 'patients')
    op.drop_column('patients', 'new_field')
```

### Example: Data Migration

```python
def upgrade():
    # Schema change
    op.add_column('medications', sa.Column('status_new', sa.String(20)))

    # Data migration
    connection = op.get_bind()
    connection.execute(sa.text("""
        UPDATE medications
        SET status_new = CASE
            WHEN status = 'stopped' THEN 'inactive'
            WHEN status = 'on-hold' THEN 'on_hold'
            ELSE status
        END
    """))

    # Complete schema change
    op.drop_column('medications', 'status')
    op.alter_column('medications', 'status_new', new_column_name='status')
```

## Data Integrity

### Referential Integrity Rules

**Patient-Centric Design**:
- All medical records require valid patient_id
- Patient deletion cascades to all related records
- Orphaned records prevented by FK constraints

**User Ownership**:
- Patients must have owner_user_id
- User deletion restricted if owns patients
- Soft delete recommended for users

**Junction Table Integrity**:
- LabResultCondition: Both lab_result_id and condition_id required
- ConditionMedication: Both condition_id and medication_id required
- Cascade deletes when parent entities removed

### Cascade Delete Behaviors

**Full Cascade** (patient deletion removes all):
- medications, conditions, lab_results
- encounters, immunizations, procedures
- treatments, allergies, vitals
- symptoms, injuries
- emergency_contacts, family_members
- insurances, shares, photo

**Partial Cascade**:
- LabResult → files, test_components, condition_relationships
- Condition → medication_relationships, lab_result_relationships, symptom_relationships, injury_relationships
- Medication → symptom_relationships, injury_relationships
- Treatment → symptom_relationships, injury_relationships
- Procedure → injury_relationships
- Symptom → occurrences, condition_relationships, medication_relationships, treatment_relationships
- Injury → medication_relationships, condition_relationships, treatment_relationships, procedure_relationships
- FamilyMember → family_conditions, shares
- User → notification_channels, preferences
- NotificationChannel → preferences

**Preserve Audit**:
- ReportGenerationAudit.user_id SET NULL on user delete
- NotificationHistory.user_id SET NULL on user delete
- NotificationHistory.channel_id SET NULL on channel delete
- ActivityLog preserves user actions after user deletion

### Soft Delete Patterns

**Boolean Flags**:
- `is_active` in: patient_shares, family_history_shares, report_templates
- `is_active` in emergency_contacts
- Allows historical record preservation

**Status-Based**:
- Medication.status = 'cancelled'
- Condition.status = 'inactive'
- Invitation.status = 'cancelled'

### Audit Fields

**Standard Audit Trail**:
- `created_at`: Record creation timestamp (NOT NULL)
- `updated_at`: Last modification timestamp (NOT NULL, auto-update)

**Present in All Tables Except**:
- Junction tables (have own created_at/updated_at)
- Reference tables without updates

**Timezone Awareness**:
- All timestamps use `get_utc_now()` for UTC consistency
- Frontend responsible for timezone conversion

### Data Validation Rules

**Application Level** (via Pydantic schemas):
- Email format validation
- Date range validation (end >= start)
- Enum value validation
- Required field enforcement

**Database Level**:
- NOT NULL constraints
- UNIQUE constraints
- Foreign key constraints
- Check constraints (future enhancement)

### Backup and Recovery Recommendations

**Database Backups**:
1. Daily full backups with pg_dump
2. Continuous WAL archiving for point-in-time recovery
3. Test restore procedures monthly
4. Store backups in geographically distributed locations

**File Backups**:
1. Backup uploads/ directory separately
2. Sync with Paperless-ngx for DMS backup
3. Verify file integrity with checksums

**Backup Verification**:
- Use backup_records table to track backups
- Store checksums for integrity verification
- Regular restore testing to non-production environment

### Data Privacy and Security

**PHI Protection**:
- Never log patient names with medical data
- Encrypt data at rest (database-level encryption)
- Encrypt data in transit (SSL/TLS)
- Access control via user permissions

**Audit Requirements**:
- activity_log tracks all data access
- report_generation_audit tracks exports
- User actions logged with timestamps

**Retention Policies**:
- Medical records: 7-10 years (configurable)
- Audit logs: 3 years minimum
- Backups: 30 days minimum

---

## Query Examples

### Common Query Patterns

**Get Active Medications for Patient**:
```python
from sqlalchemy import select

stmt = select(Medication)\
    .where(Medication.patient_id == patient_id)\
    .where(Medication.status == 'active')\
    .order_by(Medication.medication_name)
```

**Get Lab Results with Components**:
```python
from sqlalchemy.orm import selectinload

stmt = select(LabResult)\
    .options(selectinload(LabResult.test_components))\
    .where(LabResult.patient_id == patient_id)\
    .where(LabResult.status == 'completed')\
    .order_by(LabResult.completed_date.desc())
```

**Get Conditions with Related Medications**:
```python
from sqlalchemy.orm import joinedload

stmt = select(Condition)\
    .options(
        joinedload(Condition.medication_relationships)
        .joinedload(ConditionMedication.medication)
    )\
    .where(Condition.patient_id == patient_id)\
    .where(Condition.status == 'active')
```

**Search by Tags (JSONB)**:
```python
from sqlalchemy.dialects.postgresql import JSONB

stmt = select(Medication)\
    .where(Medication.patient_id == patient_id)\
    .where(Medication.tags.contains(['diabetes']))
```

**Get Shared Patients for User**:
```python
stmt = select(Patient)\
    .join(PatientShare, Patient.id == PatientShare.patient_id)\
    .where(PatientShare.shared_with_user_id == user_id)\
    .where(PatientShare.is_active == True)
```

---

## Appendix: Enum Reference

### Complete Enum Definitions

**ConditionStatus**:
- active, inactive, resolved, chronic, recurrence, relapse

**MedicationStatus**:
- active, stopped, on-hold, completed, cancelled

**MedicationType**:
- prescription, otc, supplement, herbal

**AllergyStatus**:
- active, inactive, resolved, unconfirmed

**LabResultStatus**:
- ordered, in_progress, completed, cancelled

**ProcedureStatus**:
- scheduled, in_progress, completed, cancelled, postponed

**ProcedureOutcome**:
- successful, abnormal, complications, inconclusive, pending

**TreatmentStatus**:
- planned, active, in_progress, completed, cancelled, on_hold

**EncounterPriority**:
- routine, urgent, emergency

**SeverityLevel**:
- none, mild, moderate, severe, life-threatening

**SymptomStatus**:
- active, resolved, recurring

**SymptomSeverity**:
- none, mild, moderate, severe, critical

**InjuryStatus**:
- active (currently being treated)
- healing (in recovery)
- resolved (fully healed)
- chronic (long-term/permanent effects)

**Laterality**:
- left, right, bilateral, not_applicable

**RelationshipToSelf** (patient relationship to account owner):
- self, spouse, partner
- child, son, daughter
- parent, father, mother
- sibling, brother, sister
- grandparent, grandchild
- other_family, friend, other

**FamilyRelationship** (for family history):
- father, mother, brother, sister
- paternal_grandfather, paternal_grandmother
- maternal_grandfather, maternal_grandmother
- uncle, aunt, cousin, other

**ConditionType**:
- cardiovascular, diabetes, cancer
- mental_health, neurological
- autoimmune, genetic
- respiratory, endocrine, other

**InsuranceType**:
- medical, dental, vision, prescription

**InsuranceStatus**:
- active, inactive, expired, pending

---

## Schema Diagram Legend

```
Symbols Used:
─────  Relationship line
──────> One-to-many relationship
<─────> Many-to-many relationship
FK()   Foreign key reference
PK     Primary key
UNIQUE Unique constraint
INDEX  Index exists
```

---

**Document Version**: 2.0
**Last Updated**: 2026-02-02
**Maintained By**: Development Team
**Related Documentation**:
- [01-architecture.md](01-architecture.md)
- [02-api-reference.md](02-api-reference.md)
