# User Guide

Welcome to the MediKeep User Guide. This guide will help you get started with using MediKeep to manage your medical records.

---

## Getting Started

### First Login

1. Navigate to your MediKeep instance
2. Log in with your credentials or SSO provider (Google, GitHub, or Microsoft)
3. You'll be taken to the Dashboard

### Creating Your First Patient Profile

MediKeep organizes records by patient. Your first step is to create a patient profile:

1. Click **Patients** in the sidebar
2. Click **Add Patient**
3. Fill in the basic information:
   - Name
   - Date of Birth
   - Relationship (Self, Spouse, Child, etc.)
4. Click **Save**

---

## Managing Medical Records

MediKeep supports 14 categories of medical data. Each category is accessible from a patient's profile page.

### Medications

Track your current and past medications:

- **Name** - Medication name
- **Dosage** - Amount and frequency
- **Status** - Active, Stopped, or As Needed
- **Prescriber** - Doctor who prescribed it
- **Notes** - Any additional information

### Allergies

Document allergies and reactions:

- **Allergen** - What you're allergic to
- **Reaction** - What happens when exposed
- **Severity** - None, Mild, Moderate, Severe, or Life-Threatening

### Conditions

Track diagnosed conditions:

- **Condition Name** - Diagnosis
- **Status** - Active, Resolved, or Chronic
- **Diagnosed Date** - When it was diagnosed
- **Notes** - Treatment history, symptoms, etc.

### Vitals

Record vital signs over time:

- Blood Pressure
- Heart Rate
- Temperature
- Weight/Height
- Blood Glucose
- Oxygen Saturation

The blood pressure and temperature of a blood donation also appear here, marked as coming from the
donation. To change or remove such a reading, edit the donation. A reading you entered yourself is never
changed by a donation. If you already entered the same blood pressure or temperature for the donation's
day, the donation does not add it again, so that reading is not marked as coming from the donation.

### Lab Results

Store and track lab test results:

- Upload lab reports (see [Lab Result PDF Parsing](Lab-Result-Parsing) for automatic extraction)
- Enter individual test values
- Track trends over time
- Link to standardized test codes

#### Getting useful trends

Whenever possible, enter the **value**, **unit** and **reference range** for each numeric test. The
value and range give the reading its status (Normal, High, Low), and keeping the same unit keeps
readings together.

When something is missing:

| Missing | What happens in trends |
|---|---|
| Value | The reading is left out of Latest, Average, Range and Std Dev. |
| Status (for example no reference range), or a result of Inconclusive | The reading still counts in the total, but not as Normal or Abnormal, and not toward the in-range percentage. In non-numeric trends it also has no effect on Improving or Worsening. |
| Unit | The reading may be shown on a separate card from readings that have a unit. |

So Normal and Abnormal can add up to less than the total number of readings.

### Treatments

Track treatment plans and therapies. Treatments support two modes:

#### Simple Mode (default)

Basic tracking for physical therapy, exercises, or any treatment that doesn't need per-medication detail:

- **Treatment Name** - What the treatment is
- **Type/Category** - Physical therapy, surgery, etc.
- **Schedule & Dosage** - Frequency, dosage, and timing set directly on the treatment
- **Status** - Planned, Active, In Progress, Completed, Cancelled, On Hold
- **Practitioner** - Doctor managing the treatment
- **Condition** - Related diagnosis

#### Treatment Plan Mode (Advanced)

Medication-centric treatment plans where each linked medication can have its own treatment-specific overrides:

- **Linked Medications** - Add medications from your existing medication records
- **Per-Medication Overrides** - Set treatment-specific dosage, frequency, duration, start/end dates, prescriber, and pharmacy for each medication
- **Fallback to Defaults** - When an override is not set, the base medication's value is used automatically
- **Linked Encounters** - Associate doctor visits with the treatment plan
- **Linked Lab Results** - Track lab tests related to the treatment
- **Linked Equipment** - Track medical devices or equipment used

**Switching Modes**: You can switch between Simple and Treatment Plan mode at any time using the toggle on the treatment form. Existing treatments default to Simple mode.

#### Medication Profile

Each medication's detail view includes a "Used in Treatments" section showing all treatment plans that use it. Click a treatment name to navigate directly to that treatment plan.

### Immunizations

Track vaccinations and immunization history:

- **Vaccine Name** (required) - Name of the vaccine
- **Vaccine Trade Name** - Formal/trade name (e.g., Flublok TRIV 2025-2026)
- **Date Administered** (required) - When the vaccine was given
- **Dose Number** - Dose number in a series (1-10)
- **Lot Number** - Vaccine lot number
- **NDC Number** - National Drug Code number
- **Manufacturer** - Pfizer-BioNTech, Moderna, J&J, AstraZeneca, Merck, GSK, Sanofi, or Other
- **Site** - Injection site (e.g., Left Arm, Right Deltoid, Left Thigh)
- **Route** - How it was administered: Intramuscular, Subcutaneous, Intradermal, Oral, Nasal, or Intravenous
- **Expiration Date** - Vaccine expiration date
- **Location** - Where it was administered (clinic, pharmacy, etc.)
- **Notes** - Any additional information

### Procedures

Record surgical and medical procedures:

- **Procedure Name** (required) - Name of the procedure
- **Type** - Surgical, Diagnostic, Therapeutic, Preventive, or Emergency
- **Procedure Code** - CPT or other medical code
- **Date** (required) - When the procedure was/will be performed
- **Status** (required) - Scheduled, In Progress, Completed, Cancelled, or Postponed
- **Outcome** - Successful, Abnormal, Complications, Inconclusive, or Pending
- **Facility** - Where the procedure was performed
- **Setting** - Outpatient, Inpatient, Office, Emergency, or Home
- **Anesthesia Type** - General, Local, Regional, Sedation, or None
- **Duration** - Length in minutes
- **Complications** - Any complications that occurred
- **Notes** - General notes

### Injuries

Track injuries, their treatment, and recovery:

- **Injury Name** (required) - User-friendly name for the injury
- **Injury Type** - Select from predefined injury types (managed by your administrator)
- **Body Part** (required) - Affected body part
- **Laterality** - Left, Right, Bilateral, or Not Applicable
- **Date of Injury** - When the injury occurred
- **Severity** - None, Mild, Moderate, Severe, or Life-Threatening
- **Status** (required) - Active, Healing, Resolved, or Chronic
- **Mechanism** - How the injury happened
- **Treatment Received** - Description of treatment
- **Recovery Notes** - Recovery progress notes

Injuries can also be linked to related medications, conditions, treatments, and procedures, each with an optional note. Use the link tabs on the injury, or the **Injuries** tab on the medication, condition, treatment or procedure; it is the same link either way. A record's dialog only has tabs for what is already linked: to add the first link of a kind, choose it from **+ Link** in the tab bar of the Add or Edit dialog.

### Symptoms

Track symptoms with a two-level system: define a symptom once, then log individual occurrences over time.

#### Symptom Definition

- **Symptom Name** (required) - What the symptom is
- **Category** - Symptom category
- **First Occurrence Date** (required) - When the symptom first appeared
- **Status** (required) - Active, Resolved, or Recurring
- **Is Chronic** - Whether the symptom is chronic
- **Typical Triggers** - Common triggers for this symptom

Symptoms can also be linked to related conditions, medications and treatments, each with an optional note, from the symptom or from the **Symptoms** tab on the other record (under **+ Link** until something is linked). A medication link also says how the two relate: **Related**, **Side effect**, or **Helped by medication**.

#### Symptom Occurrences

Each time the symptom occurs, log an occurrence with:

- **Date** (required) and **Time** - When the episode happened
- **Severity** (required) - None, Mild, Moderate, Severe, or Critical
- **Pain Scale** - 0 to 10
- **Duration** - How long the episode lasted
- **Location** - Where on the body
- **Impact Level** - No Impact, Mild, Moderate, Severe, or Debilitating
- **Triggers** - What triggered this specific episode
- **Relief Methods** - What helped relieve the symptom
- **Associated Symptoms** - Other symptoms present at the time
- **Resolution Notes** - How the episode resolved

MediKeep automatically tracks the total occurrence count and the date of the last occurrence. If you log an episode from before the symptom's First Occurrence Date, that date moves back to it. You can correct the First Occurrence Date by editing the symptom, but not to a day after an episode you have logged.

If you set **Severity** to `None` and have not already filled them in, **Pain Scale** is set to `0` and **Impact Level** to `No Impact`, since those are almost always the values for an episode that caused no discomfort. Both remain editable, and anything you entered yourself is left alone. If you later change the severity to something else, only the values MediKeep filled in are cleared.

### Encounters

Document visits and interactions with healthcare providers:

- **Reason** (required) - Reason for the encounter
- **Date** (required) - Date of the encounter
- **Visit Type** - Free text (e.g., Annual Checkup, Follow-Up, Consultation, Emergency)
- **Chief Complaint** - Patient's main complaint
- **Diagnosis** - Diagnosis or assessment
- **Treatment Plan** - Plan for treatment
- **Follow-Up Instructions** - Follow-up instructions
- **Duration** - Length in minutes
- **Location** - Doctor's Office, Hospital, Clinic, Telehealth, Urgent Care, Emergency Room, or Home
- **Priority** - Routine or Urgent
- **Notes** - Additional notes

### Medical Equipment

Track medical devices and equipment:

- **Equipment Name** (required) - Name of the equipment
- **Equipment Type** (required) - CPAP, BiPAP, Nebulizer, Inhaler, Blood Pressure Monitor, Glucose Monitor, Pulse Oximeter, Wheelchair, Walker, Cane, Crutches, Oxygen Concentrator, Oxygen Tank, Hearing Aid, Insulin Pump, Continuous Glucose Monitor, TENS Unit, Brace, Prosthetic, or Other
- **Manufacturer** - Equipment manufacturer
- **Model Number** - Model number
- **Serial Number** - Serial number
- **Prescribed Date** - When equipment was prescribed
- **Last Service Date** - Last maintenance date
- **Next Service Date** - Next scheduled service
- **Usage Instructions** - How to use the equipment
- **Status** - Active, Inactive, Replaced, Returned, or Lost
- **Supplier** - Equipment supplier
- **Notes** - General notes

### Insurance

Store insurance policy details with type-specific coverage information:

- **Insurance Type** (required) - Medical, Dental, Vision, or Prescription
- **Company Name** (required) - Insurance company
- **Member Name** (required) - Name on insurance card
- **Member ID** (required) - Policy/member number
- **Group Number** - Group number for employer-based plans
- **Plan Name** - Plan name or description
- **Policy Holder Name** - Name of the policy holder
- **Relationship to Holder** - Self, Spouse, Child, Dependent, or Other
- **Employer Group** - Employer name
- **Effective Date** (required) - Coverage start date
- **Expiration Date** - Coverage end date
- **Status** (required) - Active, Inactive, Expired, or Pending
- **Is Primary** - Whether this is your primary insurance of its type; you can have one for each type. Saving one as primary removes the mark from your other insurance of that type

Depending on the insurance type, additional fields are available:

- **Medical** - Primary care physician, deductibles (individual/family), copays (PCP, specialist, ER, urgent care), out-of-pocket max, coinsurance percentage
- **Dental** - Preventive, basic, and major coverage percentages
- **Prescription** - BIN number, PCN number, Group ID

Each policy also stores contact information such as customer service phone, provider services phone, website, and claims address.

### Emergency Contacts

Manage emergency contact information for each patient:

- **Name** (required) - Full name of the contact
- **Relationship** (required) - Relationship to the patient (25 options including Spouse, Parent, Child, Sibling, Friend, Caregiver, Guardian, and more)
- **Phone Number** (required) - Primary phone number
- **Secondary Phone** - Optional secondary phone
- **Email** - Email address
- **Address** - Contact's mailing address
- **Is Primary** - Mark as the primary emergency contact. There is one per patient: marking a contact removes the mark from the previous one
- **Is Active** - Whether this contact is currently active
- **Notes** - Additional notes

---

## Documents & Files

### Adding and Removing Documents

Documents are attached to individual records, such as a lab result, visit or procedure. You add and remove them in the record's form:

1. Open the record and click **Edit** (or start a new record)
2. Go to the **Documents** tab
3. Click **Add Document**, then choose **Upload new file**, or link an existing document from Paperless-ngx or Papra if you have set one up
4. Select your file (PDF, images, etc.) and add an optional description
5. To remove a file, click its trash icon (or the unlink icon for a linked document). The file is marked for deletion and can be restored until you save
6. Click **Save**. Files marked for deletion are deleted when the record is saved

When you edit an existing record, a new file is attached as soon as you add it. When you create a new record, files are attached when you save it.

The **Documents** tab in a record's view dialog is read-only. You can open and download files there and check their sync status, but not add or delete them.

### Organizing with Tags

Use tags to organize your records:
- Create custom tags (e.g., "Annual Checkup", "Urgent")
- Filter records by tag
- Apply multiple tags to a single record

---

## Sharing Records

### Sharing a Patient with Another User

You can share a patient's records with another MediKeep user:

1. Go to the patient's page
2. Open the **Sharing** tab
3. Search for an existing MediKeep user by their username or email
4. Choose a permission level:
   - **View** - Read-only access to the patient's records
   - **Edit** - Can modify the patient's data
   - **Full** - Complete access including management capabilities
5. Optionally set an expiration date
6. Send the invitation

The recipient will see the invitation in their account and can accept or decline it. Once accepted, the shared patient appears in their patient list.

### Managing Shared Access

- View who has access to your patients from the Sharing tab
- Update permission levels or expiration dates on existing shares
- Revoke access at any time
- Recipients can also remove their own access if they no longer need it
- Bulk sharing is supported - share multiple patients with one user at once (up to 50)

### Family History Sharing

Separate from patient sharing, you can share individual family members' medical history with other MediKeep users. This is useful for sharing hereditary health information (such as a parent's condition history) without sharing an entire patient record.

- Share individual family members with specific users
- Currently supports view-only access
- Recipients can see shared family member details and their conditions
- Revoke access at any time

---

## Notifications

MediKeep can send you notifications for important events through multiple channels.

### Supported Channels

- **Discord** - Receive notifications via Discord webhook
- **Email (SMTP)** - Receive notifications via email
- **Gotify** - Push notifications with configurable priority
- **Webhook** - Custom HTTP endpoint for integration with other services

### Setting Up Notifications

1. Go to **Settings** > **Notifications**
2. Add a notification channel (e.g., Discord webhook URL, SMTP email settings)
3. Test the channel to verify it works
4. Choose which events trigger notifications on each channel:
   - **Backup completed / failed** - Backup status alerts
   - **Invitation received / accepted** - Patient sharing activity
   - **Share revoked** - When access to shared records is removed
   - **Password changed** - Security alerts
   - **Two-factor turned off** - When two-factor is turned off for your account, by you or an administrator
   - **Backup code used** - When a backup code is used to sign in to your account
   - **Other devices signed out** - When your other devices are signed out
   - **Repeated incorrect codes** - When someone enters your correct password but too many wrong two-factor codes. If that was not you, change your password

### Notification History

MediKeep keeps a history of all sent notifications so you can review past alerts and check delivery status.

---

## Account Security

Both settings are under **Settings > Security**.

### Two-Factor Authentication

With two-factor authentication on, signing in with your password also asks for a 6-digit code from an authenticator app on your phone, such as Google Authenticator, Microsoft Authenticator, Aegis or 1Password. Someone who learns your password still cannot sign in without the phone.

**Turning it on**

1. Click **Turn on** next to Two-factor authentication and enter your current password.
2. Scan the QR code with your authenticator app. If you cannot scan it, type the key shown below the code into the app instead.
3. Enter the 6-digit code the app shows.
4. Save your **backup codes**: copy, download or print them, then tick the box to confirm. They are shown only once.

Turning it on signs you out on every other device. You stay signed in where you turned it on.

**Signing in**

After your password, enter the current code from the app. If you do not have your phone, choose **Use a backup code** and enter one of your saved codes. Each backup code works once. When you have two or fewer left, MediKeep reminds you to make new ones.

Each code from the app also works only once. If MediKeep says a code was already used, wait for the app to show a new one (up to 30 seconds) and enter that. After several wrong codes you have to wait before trying again; MediKeep tells you when you have one try left.

**Remembering a browser**

Tick **Don't ask again on this browser**, shown above the code boxes, before you type the code (the code signs you in as soon as the last digit is in), and that browser signs in with your password alone for the next 30 days (your administrator may set a different number, or turn the option off). Only do this on your own computer or phone: anyone using that browser would need just your password.

Settings lists your remembered browsers under **Remembered devices**. Click **Manage** to forget one or all of them; they ask for a code at their next sign-in. Changing your password, signing out other devices or turning two-factor off also forgets them all.

**New backup codes**

Click **New backup codes** and confirm with your password and a code. Your old backup codes stop working.

**Turning it off**

Click **Turn off** and confirm with your password and a code (from the app or a backup code). This also signs you out on every other device.

**Lost your phone?** Sign in with a backup code, then turn two-factor off and on again to set up your new phone. If you have no backup codes left, ask your administrator to reset two-factor for your account.

If you sign in with Google, GitHub or another identity provider, set up two-factor authentication with that provider instead. MediKeep then shows why it cannot be turned on here.

### Signing Out Other Devices

Click **Sign out other devices** to sign out of MediKeep in every other browser and on every other device, for example after using a shared computer. You stay signed in where you clicked it. Browsers you told not to ask for a two-factor code, including this one, ask for it again.

## Generating Reports

### Health Summary PDF

Generate a comprehensive PDF report:

1. Go to the patient's profile
2. Click **Generate Report**
3. Select what to include:
   - Medications
   - Allergies
   - Conditions
   - Recent Vitals
   - Lab Results
4. Click **Generate**
5. Download or print the PDF

---

## Tips & Best Practices

1. **Keep records up to date** - Update medications when they change
2. **Upload documents promptly** - Add lab results as soon as you receive them
3. **Use tags consistently** - Develop a tagging system that works for you
4. **Review regularly** - Check your records before doctor visits
5. **Share wisely** - Only share with people who need access
6. **Track symptoms over time** - Log individual occurrences to help identify patterns and triggers

---

## Need Help?

- [FAQ](FAQ) - Common questions
- [GitHub Discussions](https://github.com/afairgiant/MediKeep/discussions) - Community support
