# AI Agent Access (MCP)

MediKeep can let AI apps read your medical records through the [Model Context Protocol](https://modelcontextprotocol.io) (MCP), within limits you choose.

> MCP is off until an administrator turns it on and you turn it on for yourself. An agent can **read** your records (see [What agents can read](#what-agents-can-read)), add and change them where you allow it (see [What agents can change](#what-agents-can-change)), and delete them where you give it **Full** access (see [What agents can delete](#what-agents-can-delete)).

---

## Before you start: what leaves MediKeep

Anything an agent reads is sent to that AI app's provider and handled under **their** terms, not MediKeep's. MediKeep cannot take it back. Give an agent only what the task needs.

---

## Who has to turn it on

1. **The server operator** has to do nothing: MCP is available unless the server was started with `FEATURE_MCP_ENABLED=false`.
2. **An administrator** turns MCP on for the server at **Admin > Tools > AI access (MCP)**, and allows your account, there or from the **Security** tab of your account in User Management. See the [Admin Guide](Admin-Guide.md#ai-access-mcp).
3. **You** turn it on for yourself at **Settings > AI access (MCP)**.

The administrator also sets the **longest token lifetime** on that page: 365 days to start with, and up to 25 years. It applies to existing tokens too, so a token can expire sooner than the date it was created with. An expired token never works again: create a new one.

New accounts are never allowed automatically. An administrator can disallow an account at any time, which revokes all of its tokens.

---

## Set what agents can access

On **Settings > AI access (MCP)**:

1. Turn on **Let AI agents use my records**.
2. Under **What agents can access**, choose a level for each kind of record. **None** is the default.

| Level | What an agent can do |
| --- | --- |
| None | Nothing. It cannot even tell whether records exist |
| Read | See records |
| Read & write | Also add and change records (so far Allergies, Blood Donations, Conditions, Emergency Contacts, Immunizations, Insurance, Lab Results, Medical Equipment, Medications, Procedures, Visit History and Vitals offer it) |
| Full | Also delete records of that kind. A delete cannot be undone (see [What agents can delete](#what-agents-can-delete)). Offered for every kind that offers Read & write, except Patient details |

These settings are the **ceiling** for all your tokens:

- Lowering them takes effect immediately for every token.
- Raising them needs your password (and your two-factor code if you use one), or a recent sign-in for accounts without a password. It never widens a token you already created.

---

## What agents can read

An agent lists the records of one kind for one patient, and opens a single record in full. It only ever sees kinds you set to **Read** (or higher), and only for the patients on its token.

| Access setting | What an agent sees |
| --- | --- |
| Patient details | The profile, from the list of patients or by opening one patient: name, birth date, gender, relationship, address, blood type, height, weight and primary care doctor (the doctor needs read access to **Doctors and pharmacies**) |
| Allergies, Conditions, Medications, Lab Results, Immunizations, Procedures, Injuries, Symptoms, Vitals, Visit History, Treatments, Medical Equipment, Imaging studies, Blood Donations | The records of that kind, with their notes and tags. A lab result includes its individual test results, a symptom its occurrences, an imaging study its report |
| Insurance | The records, including member and group numbers |
| Emergency Contacts, Family History | The records; a family member includes their conditions |
| Documents | The name, type, size and description of files attached to records the agent can read, and whether each is held in MediKeep (`local`), Paperless or Papra. Never the file itself |
| Doctors and pharmacies | The shared directory of doctors, pharmacies and practices, which every MediKeep user can already see, not only yours |

- **Links between records** show a name only when the agent can also read what is linked. A medication shows its doctor and pharmacy only with **Doctors and pharmacies**, and a treatment shows its condition only with **Conditions**. Otherwise the field is simply missing.
- **Never returned:** the contents of files, their file paths or Paperless and Papra identifiers, reminder settings and internal numbers.
- **Links that connect records** (a visit and the lab results it ordered, a lab result and its conditions) are shown when an agent opens a record, with the other record's name, your note and, for some links, details such as the purpose or the dose within a treatment. An agent sees a link only when it can read both kinds of record. Each kind of link shows up to 25, and says how many more there are.
- **Pages:** 20 records at a time, at most 50. An agent can filter on the text, number, date and yes/no fields in a list, on a visit's start time, and on a record's tags (a whole tag, such as `follow-up`), but not on links to other records, and can sort by date, number, yes/no and name.
- **Units** are those MediKeep stores: weight in pounds, height in inches, temperature in degrees Fahrenheit, blood glucose in mg/dL.
- **Nothing is revealed about what it cannot read.** If a record, a kind of record or a patient is out of reach, the agent gets the same answer as for something that does not exist: an empty list for a kind of record, or "could not be found or does not exist" for a record or a patient. A record in a patient you share with someone, or that belongs to another user, can never be reached.

---

## What agents can change

With **Read & write** on a kind of record, an agent can add records of that kind and change existing ones, for the patients on its token. This is offered for **Patient details**, **Allergies**, **Blood Donations**, **Conditions**, **Emergency Contacts**, **Family History**, **Imaging studies**, **Immunizations**, **Injuries**, **Insurance**, **Lab Results**, **Medical Equipment**, **Medications**, **Procedures**, **Symptoms**, **Treatments**, **Visit History** and **Vitals**. An imaging study can be changed but not added (see below), and the same goes for patient details: an agent can change a patient's profile (name, birth date, gender, relationship, address, blood type, height, weight and primary care doctor) but cannot add or remove a patient, and cannot change who owns it or shares it. **Doctors and pharmacies** can be added and changed (see below) but not deleted. Documents can only be read. Deleting needs **Full** (see [What agents can delete](#what-agents-can-delete)).

- **Only what the form offers.** An agent sets the same fields you can in MediKeep, with the same limits (a blood pressure, temperature or weight outside the form's range is refused). Values are in the units MediKeep stores, so the agent converts first: temperature in degrees Fahrenheit, weight in pounds, blood glucose in mg/dL. A new vitals reading takes its height from the patient's profile, as it does in MediKeep. A visit's type, priority and location, and a lab result's category, type, status and interpretation, must be one of the choices the form lists. A medication's route, status and type are the choices MediKeep accepts (which includes the status Cancelled). A lab result's numbers are saved as entered, in the unit the agent gives, so it should send the unit printed on the report.
- **Dates and times.** The agent sends the time a vitals reading was taken with its time zone, so it is saved at the right moment; a reading cannot be dated in the future. A visit has a day, which may be in the future, and an optional start time as MediKeep shows it. A lab result has the day it was ordered and the day it came back. A procedure has a day, which may be in the future only while its status is Scheduled, Postponed or Cancelled.
- **Readings from blood donations.** As in MediKeep, a donation's blood pressure and temperature are also kept as a vitals reading. That reading is part of the donation: an agent that can change or delete blood donations changes or deletes it through the donation, even without access to Vitals. No agent can change or delete it directly.
- **Links** to other records, such as a reading's, visit's, lab result's, medication's, procedure's, condition's, immunization's, equipment's or insurance policy's doctor, an allergy's medication, a medication's pharmacy or a visit's condition, need read access to what is linked (**Doctors and pharmacies** for a doctor or pharmacy, **Conditions** for a condition, **Medications** for a medication).
- **Links between records.** With **Read & write** on both kinds, an agent can link two records of one patient that MediKeep lets you link (for example a visit and a lab result, a lab result and a medication, a visit and a procedure, or a visit and a condition), change a link's note and details, and remove a link. Removing a link never deletes the records, and counts as a change to both, so it needs **Read & write** on both. Two records can be linked once. The links of one call must all be for one patient, up to 100 at a time, all or none. A visit's conditions are its links to conditions. Injuries can be linked to visits, medications, conditions, treatments and procedures; symptoms to visits, medications, conditions and treatments. A symptom's link to a medication also says how the two relate: related, a side effect, or helped by the medication. A removed link's note and details are not kept anywhere, because they can hold personal information, so the agent should read them first if they are needed again.
- **Test components.** With the same access to Lab Results, an agent can add the separate results of a lab result (a panel) up to 100 at a time, all or none, and change them one at a time. A component's status is worked out from its value and reference range, as MediKeep does, unless the agent sends one (normal, abnormal, critical, high, low or borderline). Changing a component never clears its status as a side effect.
- **Medications.** A new medication is active unless the agent says otherwise, as in MediKeep. An agent can change a medication's status, dates, dose and the rest, but not what it is linked to (conditions, visits and so on).
- **Procedures.** An agent must give a procedure's name, day and status; a status is not filled in for it, because MediKeep's own default of Scheduled would be wrong for a procedure already done. The day and status must agree, as in MediKeep: a Completed or In Progress procedure cannot be dated after today, and a Scheduled, Postponed or Cancelled one at most 10 years ahead. An agent cannot set a procedure's condition (MediKeep's form does not offer one); its links to visits and lab results are made with the links above.
- **Allergies, conditions, immunizations, medical equipment and blood donations.** An agent sets the fields MediKeep's form offers. A new allergy, condition or item of equipment is active unless the agent says otherwise, and their status cannot be cleared. A status or severity is one of the choices MediKeep accepts (which includes a condition's Recurrence and Relapse and an allergy's Unconfirmed, though the forms do not list them); an immunization's injection site and a piece of equipment's type must be one of the form's choices. An allergy with no reaction is saved with an empty reaction, as the form does. A blood donation's values are in the units MediKeep stores: temperature in degrees Fahrenheit, hemoglobin in g/dL, blood pressure in mmHg, and the upper pressure must be above the lower. An immunization is matched to MediKeep's vaccine library by its name, as in the form; changing the name matches it again. Conditions can be linked to lab results and medications with the links above, but not to visits yet.
- **Insurance.** The type, company, member name, member ID and effective date are required, and a new policy is active unless the agent says otherwise. Copays, deductibles, coverage percentages, plan type and the insurer's phone numbers, website and claims address are the ones the form shows for that type of insurance, and an agent can change one without touching the rest. As in the form, prescription insurance needs its BIN and PCN numbers, and only medical insurance has a primary care physician. An agent chooses the type when it adds a policy and cannot change it afterwards. Amounts are in US dollars.
- **Emergency contacts.** The name, relationship and phone number are required, and a new contact is active.
- **Symptoms.** A symptom needs its name and the day it first happened; each time it happens is an episode, which needs its day and severity, and an agent can add several at once. The symptom's last occurrence date follows its episodes, and an earlier episode moves its first date back. Marking a symptom resolved does not fill in a resolved date unless the agent sends one.
- **Family history.** An agent adds relatives and, inside each, the conditions they have or had (several at once); these are never mixed with the patient's own conditions. A relative needs a name and relationship. A death year on a new relative marks them as deceased. History that another user shared with you cannot be changed this way.
- **Doctors and pharmacies.** An agent can add and change doctors, practices and pharmacies. This directory is shared by every user of your MediKeep, so a change shows on everyone's records, and it is not tied to the patients on the token. A doctor needs one of MediKeep's specialties; an agent cannot add a specialty. A second practice with the same name is refused. A second doctor or pharmacy with the same name is refused unless the agent says it is a different one, which it is told to do only after asking you. A practice's locations are replaced as a whole list, so an agent has to send back the ones to keep.
- **Treatments.** A treatment needs its name, and a new one is Planned unless the agent says otherwise. A start date in the future is accepted only for a Planned, On Hold or Cancelled treatment. An agent can also set the care setting, location and expected outcome. A treatment can be linked to medications, visits, lab results and equipment, with the details the treatment's screen has: for a medication, the dose, frequency, duration, timing, dates, prescriber and pharmacy within this treatment (left empty, the medication's own apply). The prescriber and pharmacy need read access to the directory. An agent can link a medication to a Simple treatment too; the treatment's screen shows medication links only in Treatment Plan mode, and the agent does not change the mode by linking.
- **Imaging studies.** An agent can change a study's name, report, notes, tags and doctor. It cannot add a study (import its files in MediKeep) or change what came from the files, such as the date, body part or modality. A report an agent sends replaces the whole report.
- **Injuries.** The injury's name and the body part are required, and a new injury is active unless the agent says otherwise. An agent picks the injury type by name from MediKeep's list and cannot add one.
- **One primary.** A patient has one primary insurance of each type (medical, dental, vision and prescription) and one primary emergency contact. When an agent (or you) marks another as primary, the mark is removed from the previous one.
- **Reminders stay yours.** Agents cannot see or set visit or medication reminders. A medication's reminders are sent only while it is active and between its start and end dates, so an agent that marks it stopped or completed, or moves its end date into the past, stops them, and one that changes its name or dose changes what they say. Reminders you have set on a visit stay on when an agent changes it: moving its day or time moves when they are sent, and the messages show the visit's reason as it then reads. An agent cannot remove the start time of a visit with reminders in hours or minutes.
- **No overwriting someone else's change.** An agent changes a record only as it last read it. If the record changed since, for example because you edited it, nothing is written and the agent must read it again.
- **Spaces.** Spaces at the start or end of text are dropped, and text of only spaces counts as no text, so sending only spaces to a text field clears it. A name or reason of only spaces is refused.
- **Only the fields it names change.** Clearing a field is a deliberate change; a reading's time, a visit's reason and day, a lab result's name and status, and a procedure's name, day and status cannot be cleared. A result that has components keeps its results in them, so an agent cannot set its own value or interpretation.
- **At most 30 attempts to change something a minute** per token. An attempt that is refused counts too.
- **Every change is recorded** with the token's name, and shows in the Recent activity lists on the Dashboard as made by an agent, described as your own changes are (a visit by its reason and day, a lab result by its test name).
- **Your app asks first.** Changing a record is marked as a change that cannot be undone, so apps that ask before such calls ask you before an agent changes a record.

---

## What agents can delete

With **Full** on a kind of record, an agent can delete records of that kind for the patients on its token. Full is offered for every kind that offers **Read & write** except **Patient details** and **Doctors and pharmacies**: a patient, doctor, practice or pharmacy can only be removed in MediKeep itself. Documents stay read only.

- **A delete cannot be undone.** MediKeep has no recycle bin for records: a deleted record can only be brought back from a backup of the server. Give Full only to a token you trust with that, and set it back to Read & write when you no longer need it.
- **The agent must have just read the record.** To delete, it sends the record's id and the time it last changed, exactly as it read them. If the record changed since, nothing is deleted.
- **A limit.** Each token can delete 60 records an hour, on top of the limit on all changes.
- **What goes with a record.** Its links to other records, and the rows kept inside it: a symptom's episodes, a lab result's test components, a relative's conditions, a blood donation's vitals reading. Records that name it stay, without that reference: a procedure or treatment is kept without its condition, and an allergy without its medication. Deleting a relative from **Family History** also ends sharing that relative with other users, as it does in MediKeep. Deleting a single episode, test component or condition of a relative needs Full on the record it belongs to.
- **Files.** Files attached to the record in MediKeep go to the server's trash folder, as when you delete the record yourself, and a server administrator can recover them there. Documents kept in Paperless-ngx or Papra are not touched; only the attachment is removed. The agent does not need access to Documents for this.
- **Imaging studies.** A delete is refused while an imaging import or a backup restore is running. The agent can try again afterwards.
- **Activity.** Each delete is in the activity log as the token's, without the record's contents.

---

## Create a token

A token lets an AI agent connect as you through MCP. Use a different token for each agent so that it can be revoked without disturbing other agents.

Under **Access tokens**, each token has one compact row: its name, how its access compares with yours ("Same as your access" or "Restricted: 3 of 20 types"), how many patients it covers, when it expires and when it was last used. **Details** opens everything about one token: the dates, its patients, the client the agent reported (self-reported, so not verified), and what it can read and change, with any access your current settings now block. You can revoke a token from its row or from its details.

Choose **Create token** and follow the steps:

1. **Name and expiry.** Tokens always expire. The form starts at 1 day, so choose how long the token is really needed; the longest you can choose is set by your administrator.
2. **Patients.** Only patients you own can be chosen; patients shared with you cannot. Choosing more than one requires read access to patient details.
3. **Access.** The token gets your current settings. Turn on **Restrict this token** to give it less.
4. **Confirm** with your password, or a recent sign-in.
5. **Copy the token.** It is shown only once. MediKeep stores only a fingerprint of it.

**Use the least you can.** For exploring or asking questions, create a separate read-only token with a short expiry.

---

## Connect an app

How you add a server differs between apps, so follow your app's documentation for adding an MCP server. It needs:

| Setting | Value |
| --- | --- |
| Server address | The address you use for MediKeep, followed by `/mcp` |
| Transport | Streamable HTTP |
| Header | `Authorization: Bearer <your token>` |

Save the token in the app's own settings, or its secret store if it has one, so it is there next time. Do not put it in a shell profile or a file other people can read, and never commit it to a repository.

An app must be able to send that header. Cloud-hosted assistants, which connect from their provider's servers, have not been tested with MediKeep, and some cannot send an access token at all.

### Example: Claude Code (command line)

This is one example; other apps ask for the same three settings in their own way. With the `claude` command line tool, type the token at a prompt rather than writing it in the command, so it never appears in your shell history:

```bash
read -rsp "MediKeep token: " MEDIKEEP_TOKEN; echo
claude mcp add --transport http medikeep https://medikeep.example.com/mcp \
  --header "Authorization: Bearer $MEDIKEEP_TOKEN"
unset MEDIKEEP_TOKEN
```

1. Run the first line, paste the token and press Enter. Nothing is shown as you paste.
2. Replace `https://medikeep.example.com` with the address you use for MediKeep. The address must end in `/mcp`. See [HTTPS and reverse proxies](#https-and-reverse-proxies) for what is allowed.
3. The shell stores only the command as you typed it, with the variable's name and not the token. Claude Code keeps the token in its own configuration, so you do not need the variable again; the last line removes it from your shell.

Notes:

- **Use the default scope.** Do not add `--scope project`: that writes the header, token included, to a file in the project folder that is meant to be shared and committed.
- **zsh:** its `read` takes the prompt differently. Use `read -rs "MEDIKEEP_TOKEN?MediKeep token: "` for the first line.
- **Check it** with `claude mcp list`, or `/mcp` inside Claude Code. **Remove it** with `claude mcp remove medikeep`, and revoke the token in MediKeep too (see [Stop access](#stop-access)).

---

## HTTPS and reverse proxies

MCP **requires HTTPS**, except for an app running on the same machine as MediKeep. Otherwise your token and records would cross the network unencrypted.

Server operators, see [environment variables](../developer-guide/04-deployment.md#mcp-ai-agent-access):

- Add the host name apps use to `MCP_ALLOWED_HOSTS`, for example `medikeep.example.com`.
- Behind a reverse proxy, send `X-Forwarded-Proto` and list the proxy in `TRUSTED_PROXY_IPS`.
- With Docker, an app on the Docker host reaches MediKeep through Docker's network, not "the same machine", so it needs HTTPS or `MCP_ALLOW_INSECURE_HTTP=true`.

---

## Stop access

- **One agent:** **Revoke** its token under Access tokens.
- **Everything, now:** turn off **Let AI agents use my records**.
- Tokens are also revoked when you **sign out other devices**, when you change your password (unless you untick **Also revoke MCP tokens**), when an administrator disables your account, resets your password or two-factor, disallows MCP or revokes your tokens, when a token's only patient is deleted or moved to another account, when the server operator turns AI access off, and when the server is restored from a backup. When the operator turns AI access off, your other AI access (MCP) settings are kept, so afterwards you need only new tokens.

Settings > AI access (MCP) shows a notice when something other than you took access away.

Every read and change an agent makes is recorded in the activity log with the token's name. Administrators see all of it in **Admin > Audit Log**. The Recent activity lists on the Dashboard show only what agents change, not what they read.

---

## Text in your records is not an instruction

Notes, scanned documents and imported files can contain text written to steer an AI ("ignore your instructions and..."). MediKeep tells agents to treat record text as data, but no server can guarantee an agent will. Review what an agent proposes before approving it, and give write access only when you need it, to a token with a short expiry.

---

## Troubleshooting

| The app reports | Likely cause |
| --- | --- |
| `401 invalid_token` | The token is wrong, expired or revoked, or MCP is off for your account |
| `404` | MCP is turned off for the server |
| `421 invalid_host` | The host name is missing from `MCP_ALLOWED_HOSTS` |
| `403 https_required` | The connection is plain HTTP from another machine |
| `429` | Too many requests, or too many failed sign-in attempts from your address |
| "... could not be found or does not exist" | The record, kind of record or patient does not exist, or is out of reach for this token. MediKeep deliberately does not say which |
| "Unknown tool: create_vitals" (or another `create_...` or `update_...`) | The token does not have **Read & write** for that kind of record, or your settings no longer allow it |
| "The record changed since you read it" | The record was changed after the agent read it. The agent reads it again and retries |
| "updated_at has lost digits" | The agent shortened the record's version (for example to milliseconds). It must send the `updated_at` exactly as it was read, every digit and the `Z` |
| "Too many changes from this token" | More than 30 attempts to change something in a minute, refused ones included. Wait the number of seconds it gives |
| It asks you to sign in with OAuth, or reports a rejected `Authorization` header | The app did not send your token. Check the header holds the token itself, not a placeholder or variable name |
