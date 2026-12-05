# HMS_mark2: User Operation Guide

**Application:** HMS_mark2 (Streamlit four-role prototype)  
**Guide status:** Based on the current source and hands-on walkthrough on 30 November 2026  
**Audience:** Local demonstrators, administrators, clinicians, nurses, and patients

> **Prototype notice:** The login screen labels this an “Academic prototype — not a clinical or emergency-care system.” Use synthetic data only. Follow real hospital policies and emergency procedures outside this prototype.

## Contents

1. [Introduction](#chapter-1-introduction)
2. [Starting the application](#chapter-2-starting-the-application)
3. [Login and authentication](#chapter-3-login-and-authentication)
4. [Admin portal](#chapter-4-admin-portal)
5. [Doctor portal](#chapter-5-doctor-portal)
6. [Nurse portal](#chapter-6-nurse-portal)
7. [Patient portal](#chapter-7-patient-portal)
8. [End-to-end demonstration](#chapter-8-end-to-end-demonstration)
9. [Troubleshooting](#chapter-9-troubleshooting)
10. [Current limits and planned work](#chapter-10-current-limits-and-planned-work)

## Chapter 1: Introduction

HMS_mark2 is a local web application for basic account administration, appointment scheduling, patient-managed information, scoped record sharing, report upload and review, nurse tasks, and audit/access history. The four portals use one application and database. Role checks and patient consent/access grants determine which information each user can see.

| Portal | Who enters it | Main responsibilities |
|---|---|---|
| Admin | Bootstrapped administrator | Facilities, doctor approvals, nurse accounts and assignments, specializations, emergency access decisions, audit streams |
| Doctor | Self-registered doctor after admin approval | Workplace and schedule setup, appointment status, patient relationship requests, authorized observations/reports, tasks, emergency and transfer requests |
| Nurse | Account created by admin | Assigned patient list, assigned task updates, same-day appointment queue, observations for assigned patients |
| Patient | Self-registration | Profile, appointments, history, observations, report uploads, doctor relationship and record sharing controls |

```mermaid
flowchart LR
  A[Admin portal] -->|approvals, facilities, accounts| HMS[HMS_mark2 Streamlit app]
  D[Doctor portal] <-->|authorized clinical work| HMS
  N[Nurse portal] <-->|assigned work and observations| HMS
  P[Patient portal] <-->|appointments, records, consent| HMS
  HMS --> S[Role and consent checks]
  S --> DB[(Configured SQL database)]
  HMS --> U[(Private upload directory)]
```

The default configuration uses SQLite and a local upload directory. Environment variables can point the app to another database or upload directory. An accepted doctor-patient relationship permits relationship-level functions but does **not** itself reveal reports, observations, or history entries; patients share those items or categories separately. Administrators can manage access workflows but the UI explicitly says they do not receive unrestricted clinical browsing access.

## Chapter 2: Starting the application

### Prerequisites

- Windows with Python 3.11 recommended (the project’s tested environment uses Python 3.11).
- PowerShell or another terminal, access to the project directory, and a browser.
- Internet access may be required to install dependencies if they are not already cached.
- For scanned-document OCR, install Tesseract separately and configure its executable path. Text-based PDFs do not require OCR.

### First-time setup

Open PowerShell and change to the revised project folder. From the repository root:

```powershell
cd .\HMS_mark2
```

Create and activate a virtual environment, install the pinned dependencies, and prepare local environment settings:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks activation, either use an approved execution policy for the current user or run the environment interpreter directly, for example `& .\.venv\Scripts\python.exe -m streamlit run app.py`.

Set a strong local administrator credential, then bootstrap the first administrator. Use your own password; do not copy a demonstration password into a real environment:

```powershell
python -m hms.bootstrap --email admin@example.com --password "choose-a-long-password"
```

The app initializes database tables on startup. Bootstrap is the explicit initial admin creation step; no separate migration command is required by the current README. `HMS_mark2/.env.example` documents the configurable settings, including database URL, upload directory, secret key, admin bootstrap values, and optional Tesseract path. Keep local secrets private.

### Run and stop

From `HMS_mark2` with its virtual environment active:

```powershell
streamlit run app.py
```

Streamlit prints a local URL, usually `http://localhost:8501`. Open the **Local URL** printed by your terminal. The port can differ if 8501 is already in use. Keep the terminal open while using the app. Press **Ctrl+C** in that terminal to stop the server. To restart, run the same `streamlit run app.py` command again. Use the same `.env` and working directory so the app connects to the same database and uploads.

### Startup checks and common errors

- **`streamlit` is not recognized:** activate the project environment or invoke `python -m streamlit run app.py` with that environment’s Python.
- **Module not found:** confirm the terminal is in `HMS_mark2`, activate its `.venv`, and run `pip install -r requirements.txt`.
- **Port is occupied:** use the alternate local URL/port printed by Streamlit, or stop the other local Streamlit process.
- **Sign-in rejects the initial admin:** confirm bootstrap completed successfully and the app is using the same database URL as the bootstrap command.
- **Upload/OCR issue:** verify upload-directory permissions. OCR of scanned pages requires a working Tesseract installation and configured path; extracted text remains unverified until clinician review.

## Chapter 3: Login and authentication

1. Open the local URL printed by Streamlit. The landing page is titled **Hospital Management System**.
2. Choose the **Sign in** tab.
3. Enter the account’s email in **Email** and its password in **Password**.
4. Click **Sign in**. The application reads the account role and opens the corresponding portal. The sidebar displays **Signed in as**, the email, and role.
5. The sidebar shows a live local clock with seconds and the desktop/server timezone. Appointment forms use the same local system clock and timezone. To leave the account, click **Sign out** in the sidebar. Sign out clears the current Streamlit session; it does not stop the server.

Patients and doctors use the other two tabs, **Register as patient** and **Register as doctor**. Patient registration requires **Full name**, **Email**, **Phone (optional)**, and **Password**; **Create patient account** creates the account, shows a patient code, and signs the patient in. Doctor registration requires **Full name**, **Email**, **License number**, **Qualification**, **Phone**, and **Password**; **Submit doctor registration** creates a pending doctor account and signs the user in, but clinical tools remain disabled until admin approval.

| Role | How account is obtained | Portal access |
|---|---|---|
| Admin | Created with the bootstrap command | Administrator portal |
| Doctor | Admin invitation or public self-registration, then admin approval | Doctor portal; clinical tools disabled while pending |
| Nurse | Created by an administrator | Nurse portal |
| Patient | Public self-registration | Patient portal |

Signed-in users can expand **Change password** in the sidebar, enter current/new/confirmation passwords, and click **Update password**. The app ends that session and requires sign-in with the new password; other sessions are invalidated. To reset a forgotten password, open **Password reset**, submit the account email, then follow the one-time reset token flow. Email sending is not configured; for a private local demo only, set `HMS_LOCAL_TOKEN_DISPLAY=true` in `.env` to display the reset token. Reset tokens expire after 30 minutes and are single use. Never enable token display on a shared or production system. The nurse form’s “change after first sign-in” is guidance only; there is no forced first-login change state. Account suspension/reactivation is controlled from Admin → **Accounts**. Inactive/suspended users are signed out when the account status changes. Invalid credentials produce an inline sign-in error; the exact text may vary with the validation path.

## Chapter 4: Admin portal

### 4.1 Sign in and overview

Sign in using the bootstrapped administrator email and password. Confirm **Administrator portal** is shown. The screen states: “Admins do not receive unrestricted clinical browsing access.” The **Overview** metrics include Patients, Doctors, Nurses, Appointments, Pending access requests, Active admissions (“Not configured”), Pending doctor approvals, and Recent activity. Below these, expand a doctor to review account/approval status, assigned workplaces, published weekday hours and capacity, recent attendance, upcoming or pending leave, appointments today/tomorrow, and completed consultations. The admin view is for operational oversight, not unrestricted clinical-record browsing.

The sidebar sections include **Overview**, **Facilities**, **Operations & calendar**, **Admissions**, **Diagnostics**, **Privacy requests**, **Doctors**, **Accounts**, **Patient identity & duplicates**, **Medicine catalogue**, **Nursing task types**, **Specializations**, **Emergency requests**, and **Audit**.

### 4.2 Set up facilities

1. Open **Facilities** and create the hospital name and city.
2. In the same section, add departments, consultation rooms, wards, and beds. A room is for an outpatient appointment; a ward is an inpatient area; beds belong to wards.
3. Use **Assign doctors to this hospital** to assign an approved doctor and department. Doctors cannot add their own facility affiliation.
4. Expand the facility map to review its departments, rooms, wards, beds, and assignments. Deactivation makes workplaces unavailable; reactivation requires management to reassign doctors.

Example: Sunrise Hospital → Cardiology department → Consultation Room 12; Ward A → beds A-01 and A-02. Operations & calendar assigns existing rooms to bookings, while Admissions uses existing beds. Do not create those resources again there.

### 4.3 Review doctor registrations

The **Doctors** section also shows expandable operational status cards. Open a doctor’s card to check their workplace, schedule, attendance, leave, and appointment workload. Use **Management scheduling and leave** below the cards to publish or change their hours and review leave requests.

An Admin can invite a Doctor from **Doctors**. This uses a local simulated invitation because email delivery is not configured. Set `HMS_LOCAL_TOKEN_DISPLAY=true` in `.env` on a private local machine before creating the invite; the app displays the one-time token once. The invite link is opened with `?invite=<token>` on the app URL. The invitation URL opens a dedicated password setup page, showing the invited doctor name and email (login name) without the other registration tabs. After password setup it displays the Doctor Code. The account then appears pending in Admin → **Doctors** and still needs explicit approval. The invitation stores only the token hash and expires after 72 hours.

Alternatively, a doctor can still use **Register as doctor** on the sign-in page and wait for Admin approval. Both paths are supported.

1. Open **Doctors**.
2. Review the pending-doctor rows and the displayed identity/license/qualification information.
3. Click **Approve** to enable clinical tools, or **Reject** to decline the registration.
4. Confirm the doctor is no longer pending (and check the doctor’s account status under **Accounts** if needed).

The invitation form includes **Doctor name**, **Doctor email**, **License number**, **Qualification**, **Phone**, **Department**, and **Specializations**. Choose the doctor’s details and click **Create doctor invitation**. The invite token is shown once only in local development mode. The invited doctor establishes their password; Admin approval remains required. No invitation email is sent in the current build.

### 4.4 Create and manage nurse accounts

1. Open **Accounts** and find **Create nurse account**.
2. Enter **Nurse name**, **Work email**, **Department**, and **Temporary password**.
3. Click **Create nurse account**. Verify the success notice and the account in the user list with role and status.
4. Share the temporary credential through a secure channel. The page asks the nurse to change it after first sign-in; the nurse can use the sidebar **Change password** form, but the application does not force this change before portal use.
5. Use the user-row **Suspend** or **Reactivate** action to change an account’s active status. Confirm the status shown in the list.

The system supports a Nurse role, but there is no admin form for laboratory technicians, radiologists, pharmacists, or other staff roles.

### Patient identity and possible duplicates

Open **Patient identity & duplicates**. Newly registered patients appear with identity status **pending**. This is an optional manual status: it does not block login or patient use, and the app does not inspect identity documents. Follow the hospital’s approved registration procedure outside the app, record only a minimal **Review note**, then click **Mark identity verified** or **Reject identity**. The app records reviewer and time and writes an audit event; it does not itself prove identity. A rejection does not delete the patient or merge records.

To flag a possible duplicate, select **Patient record A** and **Patient record B**, enter **Reason for review**, and click **Flag for review**. In **Duplicate review queue**, review the reason and either **Confirm possible duplicate** or **Mark as different patients**, with an optional review note. No records are merged by these controls. A safe transactional merge is not available yet.

### Medicine catalogue

Open **Medicine catalogue** to add only items from your institution's approved formulary. Enter **Medicine name**, optional **Composition or salt (optional)**, **Strength**, and **Dosage form**, then click **Add medicine**. Verify it appears under **Active catalogue items**. The app provides no default medicines, interaction checking, allergy checking, or clinical validation of catalogue data.

### 4.5 Assign nurses to patients and create tasks

To assign a nurse to a patient, use **Assign nurse to patient** on **Accounts**:

1. Select a nurse in **Nurse** and a patient in **Patient**.
2. Click **Assign patient**.
3. Verify the **Nurse assignment saved** confirmation. The nurse should then see the patient under **My shift** and in the observation form’s **Assigned patient** selector.

If the form is available, create a task using **Create nursing task**:

1. Choose **Assigned nurse and patient**.
2. Enter **Task** and **Instructions**.
3. Select **Priority** (`low`, `normal`, `high`, or `critical`).
4. Click **Assign task**. Confirm the task appears in the nurse’s **My shift** list and in the doctor’s task progress list when viewed as the assigning doctor.

Admins configure reusable task labels in **Nursing task types**. The label is not an assigned task and does not perform or record care. Admin or Doctor then creates a patient-specific task for an assigned Nurse, with a title, instructions, priority, and optional due time. Nurses update task status in their shift view; observations and medication events are recorded through their separate workflows.

### 4.6 Add specializations

1. Open **Specializations**.
2. Review the current code/name list.
3. Enter **Code** and **Name**, then click **Add specialization**.
4. Verify the new item in the list. Doctors can then choose it in **Profile & assigned workplace** and click **Save specializations**.

### 4.7 Handle emergency access requests

The **Emergency requests** section shows doctor, patient, urgency, and reason/context for pending requests. Review each request against local procedures; this prototype is not an emergency response service.

1. Review the requesting doctor, patient, urgency, reason, and requested scope. The doctor requests reports or observations without entering hidden record IDs; Admin can choose a narrower set from the patient’s report/observation list.
2. For approval, set **Grant hours** (1–72; the displayed standard is 6 hours), enter a **Decision note**, and select only the profile, reports, and observations needed. Click **Grant scoped access** or **Reject request**.
3. The system generates the numeric **Grant ID** when Admin approves. The approval notice shows it, and later lists it as **Review Grant #...**. The separate **Emergency request #...** is not the grant number.
4. After use, open the grant review expander, record whether it was justified, add governance notes, choose any corrective action, and submit the post-access sign-off.
5. To log a specific report disclosure within an active grant, choose the approved grant and a report from the dropdowns, then click **Record disclosure**. The report code is shown in the selector. This writes an in-system audit entry; it does not transfer a report to another hospital.

Emergency access is internal to this HMS and requires Admin approval. It is not emergency dispatch or a fallback when no Admin is available. Restricted/highly restricted records still require separate record-level permission; an emergency grant does not override that gate. Follow local emergency procedures outside the app when required.

### 4.8 Audit and access history

1. Open **Audit**.
2. Under **Audit Stream**, choose **System Events (AuditEvent)** or **Access & Disclosure History (AccessHistory)**.
3. Optionally enter an **Filter action keyword (e.g. login, emergency, grant, report)**.
4. Review the listed events (up to 150 are shown). Use the stream appropriate to the question: system/security events versus patient-access/disclosure history.

The audit view is read-only. It records application activity; it is not a general patient-record search.

### 4.9 Patient management, privacy requests, logout

Patient accounts register themselves; patients may revoke relationships and grants directly in **Sharing & transfers**, or submit a request for Admin review in **Privacy requests**. Configure hospital locations and their departments, rooms, wards, beds, and doctor assignments together in **Facilities**.

In **Operations & calendar**, review booked appointments and assign a configured consultation room. Manage doctor working hours, minimum capacity, leave requests, and ward-round visits under **Doctors**. Approving leave blocks future slots and notifies patients who already booked during that period.

In **Admissions**, admit a patient to an existing bed, transfer an active admission to another available bed, and discharge with a required summary. Admission history is retained. In **Diagnostics**, create services and capacity-limited slots; review referred bookings and enter technical text results for doctor verification.

In **Privacy requests**, review patient-submitted requests and approve or reject them. Approval can revoke a relationship/grant or issue scoped access as applicable.

Click **Sign out** in the sidebar when finished.

## Chapter 5: Doctor portal

### 5.1 Sign in and approval

1. Sign out of Admin and return to the landing page.
2. In **Sign in**, enter the doctor’s self-registered **Email** and **Password**, then click **Sign in**.
3. Confirm **Doctor portal** and the sidebar role. If approval is pending, a warning says “Your registration is pending administrator approval. Clinical tools are disabled.” Ask an admin to review **Doctors**; no clinical workflow is available until approval.

### 5.2 Profile and workplaces

The doctor menu includes **Profile & assigned workplace**, **Calendar & attendance**, **Patients**, **Observations & reports**, **Appointments**, **Calendar & diagnostics**, **Inpatient care**, **Clinical scribe (mock)**, **Nursing tasks**, **Emergency access**, and **Transfers**.

Open **Profile & assigned workplace** to review the doctor code/license and the hospital/department assigned by management. Doctors cannot add or change their facility assignment. Choose specialties and click **Save specializations**; contact management to change the assigned hospital or department.

### 5.3 Schedule and attendance

Open **Calendar & attendance**. Working days and hours are published by management. Select a date to view the published hours, booked appointments, and any bedside ward-round visits with the patient’s ward and bed.

Use **Check in** and **Check out** to record attendance; these controls do not set working hours or change patient booking slots. Choose **Appointments per hour** to set your capacity at or above the management minimum. Contact management if the published schedule is incorrect.

Submit **Request leave** with a start/end date and time for a day or longer period. The request is pending until Admin approves or rejects it. Approved leave removes overlapping slots from patient booking. Patients already booked during that period receive an in-app notification and can choose another time with the same doctor or another available doctor at the original time; their existing booking remains flagged until they confirm a change.

### 5.4 Patient relationships and authorized records

In **Patients**, search by **Search by patient code** and click **Search**. From the patient identifier result, click **Request care relationship**. The patient must separately accept the request. Incoming requests can be **Accept**ed or **Reject**ed. The relationship list shows identifiers only. An accepted relationship alone does not authorize reports, observations, or history entries.

Open **Observations & reports** to work only with information explicitly shared by the patient, an approved transfer, or an approved emergency scope. Select an authorized patient. Review authorized observations/history and use **Mark reviewed** where available. Patient-submitted corrections can be **Accept correction** or **Reject correction**; the original remains preserved.

For an existing report, the doctor can use **Download report**, review duplicate candidates and select **Set #n as Canonical Master**, and handle extracted findings with **Accept finding** and **Finalize clinical review**. Review before finalizing; extraction is not a diagnosis. To add an existing file for an authorized patient, use the report uploader, choose **File** and **Type** (`laboratory`, `imaging`, `prescription`, `discharge`, `other`), then click **Upload**.

There is no unrestricted patient search. A booked appointment by itself does not grant access to historical records; the encounter doctor can author documents only for their own appointment once it is in progress.

### 5.5 Appointments and consultation state

The Doctor portal **Overview** summarizes today's and tomorrow's appointment counts and patient codes, consultations completed today and in total, open tasks assigned by the doctor, the next seven days of published hours, and pending/upcoming leave. Open **Appointments** to review the queue. Visits are grouped by date, newest date first; times within a day are chronological. A nurse assigned by the administrator to this doctor’s queue moves an appointment from Booked to Arrived and then Ready. Only assigned nurses see that doctor’s shared queue. Click **Start consultation** when Ready; the consultation workspace opens with the clinical report, prescription, and consent-gated Clinical Scribe (mock). Existing in-progress visits can be reopened; completed documents can be reviewed. Changes by another portal refresh automatically within about two seconds while signed in.

### 5.6 Author a clinical report

Once an appointment is **In Progress** (or completed), expand **Clinical report and prescription** in its appointment card. Enter the available sections: **Presenting complaints**, **Symptoms and duration**, **Relevant medical history**, **Examination findings**, **Assessment / provisional clinical impression**, and **Treatment / follow-up plan**.

1. Click **Save clinical report draft** to save an editable, private-to-encounter draft version. Repeat after changes; each save is retained as a new version.
2. Complete presenting complaints, assessment, and treatment/follow-up plan before clicking **Finalize clinical report**.
3. Verify the finalized status/version and timestamp in the appointment card. Finalized snapshots cannot be edited in place.
4. To correct a finalized report, click **Create report amendment**, edit the new draft, and finalize it. The original stays in history and the amendment identifies the report it amends.
5. The patient sees finalized reports under **Clinical reports & prescriptions**. The encounter doctor sees reports on their own appointment. Cross-doctor sharing of these documents is not yet wired to the patient sharing controls.

These fields record the clinician's own text. The app does not generate or validate diagnoses.

### 5.7 Create a prescription

An administrator must first populate **Medicine catalogue** with the institution's catalogue. In the encounter's **Clinical report and prescription** section, choose **Number of medicines** (1–5). For each item, choose **Medicine**, enter **Dose**, choose **Route**, and enter **Frequency**, **Duration**, and optional **Instructions**. Catalogue name, composition (if entered), strength, and dosage form are shown from the selected item.

1. Click **Save prescription draft** to save a version. Continue editing to append further draft versions.
2. Complete dose, route, frequency, and duration for each medicine, then click **Finalize prescription**.
3. Verify the finalized prescription/version in the encounter and in the patient's **Clinical reports & prescriptions** page.
4. Use **Create prescription amendment** to draft a correction; finalization preserves the prior version.

The system does not select medicines for the doctor, verify an indication, check allergies/interactions, or automatically prescribe. Catalogue data is locally entered and not validated by the app. This is not a medication recommendation.

### 5.8 Assign and track nursing tasks

In **Nursing tasks**, select the assigned nurse/patient and configured **Task type** (the category is shown from that type), enter **Task** and **Instructions**, choose **Priority**, optionally set **Due date** and **Due time**, and optionally choose an **Ordering doctor**. Click **Assign task**. Confirm the task appears in **Task progress**. Nurses see the category, type, due time, priority, and instructions under **My shift**. A delay or cancellation requires an outcome/reason.

### 5.9 Emergency access and transfers

In **Emergency access**, enter **Patient code**, **Reason**, **Urgency**, and **Clinical context**. Select the requested scope using **Request patient profile access**, **Request all reports**, **Or request specific report IDs (comma separated)**, and/or **Specific observation IDs (comma separated)**. Click **Submit emergency request**. An administrator reviews the request under **Emergency requests**. Use normal hospital emergency procedures; this form is not emergency dispatch.

Use **Transfers** to request a transfer package through the on-screen patient/item selection and consent flow. Patient consent controls whether the transfer is released; the patient can revoke transfer access from **Sharing & transfers**. The prototype does not verify external institutions.

### 5.10 Calendar, diagnostics, and inpatient care

Use **Calendar & diagnostics** to review your calendar, submit referrals for patients with an active care relationship, and verify/release diagnostic results referred by you or covered by your active care relationship. Result release is explicit; patients only see released results.

Use **Inpatient care** to view and update admissions where you are the treating doctor, add a patient to a ward/bed, transfer beds, or discharge with a summary.

### 5.11 Clinical scribe (text-only mock)

In an active encounter, obtain and record explicit consent before starting a scribe session. The mock does not access a microphone, store audio, or run speech recognition. Paste/type a transcript using labels such as `Presenting complaint:`, `Symptoms:`, `History:`, `Exam:`, `Assessment:`, or `Plan:`. Review and approve extracted fields, then choose **Apply reviewed fields to report** to place them into editable report fields. Highlighted terms are prompts for human review, not diagnoses. The doctor must check and manually edit the report before saving or finalizing it.

Click **Sign out** in the sidebar to end the session.

## Chapter 6: Nurse portal

### 6.1 Sign in and dashboard

Sign in with the nurse’s **Work email** and the credential supplied by Admin. Confirm **Nurse portal** and the displayed nurse name/department. The tabs are **My shift**, **Patient queue**, **Record observations**, **Medication administration**, **Shift handover**, and **Notifications**.

**My shift** shows assigned patients and open tasks, including task category/type and due time. The other tabs provide an event-based medication administration record, structured handovers, and in-app notifications. The **Inpatient patients** tab lists active admissions for your assigned patients. Medication schedules are not generated.

### 6.2 Work a nursing task

1. In **My shift**, locate the task card. It shows title, patient code, priority, current status, and instructions when provided.
2. Set **Update task** to `accepted`, `in_progress`, `completed`, `delayed`, or `cancelled`.
3. Enter a useful **Outcome or reason** (especially for delayed or cancelled tasks).
4. Click **Save task update**. Verify **Task updated.** and the refreshed task status. Completed/cancelled items are removed from the open-task count/list.

### 6.3 Manage the appointment queue

Open **Patient queue** and review **Shared appointment queue**. Appointments are grouped by date, newest first. The administrator must assign you to each doctor queue you should access; assigning you to a patient for nursing care alone does not grant appointment-queue access. For a row in **Booked**, click **Verify arrival**; it changes to Arrived. For **Arrived**, click **Mark ready for doctor**; it changes to Ready. For **Ready**, **Mark no show** is available. Changes by other portals refresh automatically within about two seconds while signed in.

### 6.4 Record an observation

The nurse must first be assigned to the patient by an administrator. Open **Record observations** and:

1. Choose the patient in **Assigned patient**.
2. Select a **Measurement**: `blood_pressure`, `heart_rate`, `spo2`, `temperature`, `respiratory_rate`, `glucose`, `height`, or `weight`.
3. Enter **Value** and **Unit**. Default units appear for heart rate (`bpm`), oxygen saturation (`%`), temperature (`C`), respiratory rate (`breaths/min`), glucose (`mg/dL`), height (`cm`), and weight (`kg`). Confirm the unit is appropriate before saving.
4. For `blood_pressure`, enter **Systolic** and **Diastolic**; the form also contains a generic Value input, but the blood pressure reading is stored as the systolic/diastolic pair. For `glucose`, select **Glucose timing** (`fasting`, `post_meal`, `random`).
5. Click **Record observation**. Verify “Observation recorded and awaiting clinical review.”

Example demonstration-only entries: heart rate `72 bpm`; SpO₂ `98 %`; or blood pressure `120/80 mmHg`. These are illustrative values only. The form records the observation at submission time; it does not expose a time selector. The patient/doctor can view it only according to the app’s record authorization rules, and clinical review is still pending.

### 6.5 Record a medication administration event

Open **Medication administration**. Review the displayed finalized prescription and its catalogue items. Confirm the patient's identity, select the prescribed item, and choose an outcome (`administered`, `refused`, `missed`, `delayed`, or `withheld`). For an administered event, enter actual dose and route. For other outcomes, provide a reason. Add patient response/remarks if appropriate and click **Record administration event**. The event is linked to the exact finalized prescription version and displayed in **My recent administration events**. The doctor receives an in-app update.

The prototype does not create dose schedules, calculate due doses, validate medication safety, or mark doses administered automatically. It records only the nurse-entered event.

### 6.6 Prepare or acknowledge a handover

Open **Shift handover**. Select an assigned patient and another active nurse assigned to the same patient. Enter current care status, select outstanding tasks and observations requiring follow-up, and add pending medication notes, care updates, and remarks. Click **Create handover**. It is saved as a new history record and the incoming nurse receives a notification. The named incoming nurse can review the record and click **Acknowledge handover**; the outgoing nurse cannot acknowledge it. Existing handovers remain in history.

### 6.7 Review notifications

Open **Notifications** to see unread count and recent assignment, task, due-time, appointment, finalized-order, and handover updates. Use **Mark read** on an item or **Mark all read**. Linked record identifiers are shown where available. The notification does not grant extra patient access; role and assignment checks still govern the underlying record.

Click **Sign out** in the sidebar when finished.

## Chapter 7: Patient portal

### 7.1 Register and sign in

1. On the landing page, open **Register as patient**.
2. Enter **Full name**, **Email**, optionally **Phone (optional)**, and **Password**.
3. Click **Create patient account**. Verify the success message and generated patient code. The app signs the new patient in automatically.
4. On later visits, use **Sign in** with the registered email and password.

The app issues a patient code but does not perform external identity verification. Keep the code available for doctor relationship requests.

The patient sidebar has **Profile**, **Appointments**, **Health measurements**, **History panels**, **Reports**, **Clinical reports & prescriptions**, **Doctors & facilities**, **Sharing & transfers**, **Emergency history**, and **Access History & Disclosures**.

### 7.2 View or update profile

Open **Profile**. The form fields are **Full name**, **Date of birth**, **Sex** (blank/female/male/other/prefer_not_to_say), **Phone**, **Address**, **Blood group**, **Emergency contact name**, and **Emergency contact phone**. Update the fields and click **Save profile**. Verify the saved values remain on the page.

### 7.3 Book an appointment

Open **Appointments**. Patients can choose today through the next seven days. A doctor only offers slots on dates covered by management-published hours or a date-specific schedule override. Under **Book a hospital appointment**, choose one of the available routes:

**By specialty**

1. Choose **By specialty**.
2. Choose the offered specialty. The **Specialty** selector appears only when the public directory has approved doctors with specialties.
3. Choose from the doctors shown for that specialty.
4. Choose a **Date** (today or later), then a time from **Available appointment slot**.
5. Enter **Reason for visit**, review the doctor/date/time, and click **Confirm appointment**.

**General check up**

Choose **General check up**, select the doctor, date, and available slot, enter a reason, then click **Confirm appointment**. The route prefers doctors with the `general_medicine` specialization; if none are configured, the list falls back to available doctors.

**Not sure about the problem**

Choose **Not sure about the problem**, select a doctor, date, and slot, enter a reason, then confirm. This creates a `general_triage` appointment type; it does not run AI triage or diagnose the patient.

Available times use the published schedule and doctor capacity. A booked slot or approved leave is not bookable. In **My appointments**, review date/time, doctor, type, and status. If approved leave affects an existing booking, an alert appears with replacement options: another time with the same doctor or another doctor available at the original time. Confirm one option to update the appointment. Other rescheduling remains unavailable. The nurse advances a future appointment to Arrived and Ready before the doctor can start it. The patient can cancel an appointment while it is booked or arrived.

### 7.4 Maintain history and measurements

Under **History panels**, choose a section (`general_history`, `allergy`, `medication`, `condition`, `surgery`), enter **Description** and the optional notes/reaction/date fields shown, then click **Add**. These are patient-entered entries; they are not automatically clinician-verified.

Under **Health measurements**, choose a type from `blood_pressure`, `glucose`, `hba1c`, `height`, `weight`, `temperature`, `spo2`, or `eye_prescription`. Enter **Measurement date** and **Measurement time**, then complete the fields shown for the selected type and click its **Save ...** button. Blood pressure asks for **Systolic (mmHg)** and **Diastolic (mmHg)** and saves with **Save BP**. Glucose asks for **Unit** (`mg/dL` or `mmol/L`), value, and **Kind** (`fasting`, `post_meal`, `random`), then **Save glucose**. Weight offers `kg`/`lbs`; height offers its configured unit/entry; temperature uses its configured input; `hba1c` and `spo2` use their value fields. Eye prescription asks for right/left sphere, cylinder, axis, and visual acuity, then **Save prescription**. Review the history labels to distinguish patient-submitted/unverified entries from clinician-reviewed items.

If an entry needs correction, use its correction request controls, provide the reason and proposed value, and click **Submit correction**. The original record is retained pending review; the patient does not directly overwrite a clinician-authored record.

### 7.5 Upload and review reports

1. Open **Reports** and find **Upload report**.
2. Choose a supported file (`PDF`, `PNG`, `JPG/JPEG`, `TIF/TIFF`, or `WEBP`).
3. Choose **Report type**: `laboratory`, `imaging`, `prescription`, `discharge`, or `other`.
4. Optionally choose doctors under **Share this report now (optional; default is private)** and set **Permission duration**. Sharing choices require an existing doctor relationship; leaving this blank keeps the report private.
5. Click **Upload**. Confirm the upload notice, which says extraction is unverified until a doctor reviews it.
6. Review duplicate-candidate warnings and extracted finding snippets if shown. Use **Download original** to retrieve the uploaded file, **Flag error** to report an issue, and **Compare Two Reports Side-by-Side** when at least two reports exist.

PDF text-layer extraction is available. Scanned-page OCR depends on local Tesseract configuration. Extracted text/findings are not a diagnosis and remain unverified until clinician review. The doctor reviews authorized reports from **Observations & reports**.

### 7.6 Doctor directory, sharing, transfers, and history

In **Doctors & facilities**, review active facilities, doctors, specialties, and displayed availability reasons. Click **Request relationship** for a doctor; the doctor can accept or reject the incoming request. A doctor relationship alone does not share clinical items.

In **Sharing & transfers**, select a doctor relationship and use the relevant controls to grant an existing report, category, observation, or history entry. Permission-duration choices are **24 hours**, **7 days**, **30 days**, **90 days**, and **Until revoked**. Review current grants/status and use revoke controls when access should end. Accepting a relationship is separate from granting each record. Transfer packages awaiting consent can be **Consent**ed or **Decline**d; a consented transfer’s access can later be revoked.

Use **Emergency history** to review emergency-access activity. **Access History & Disclosures** shows access and disclosure events. Patients can classify reports, observations, prescriptions, and diagnostic results. A restricted/highly restricted label requires an additional record-specific grant, with purpose and expiry, on top of ordinary sharing permission.

Use **Admissions** to review your own admission and discharge history. Under **Diagnostic Tests**, select a service and an available referred slot, then review released results. In **Sharing & transfers**, classify eligible records as standard, restricted, or highly restricted; restricted records require an additional purpose-specific, time-limited grant to the doctor. You can submit a privacy request for Admin review, and can still revoke access directly. Click **Sign out** in the sidebar to end the patient session.

**Clinical reports & prescriptions** displays only finalized documents for this patient's account. Drafts are not shown. A report or prescription amendment appears as a separate document so the prior finalized version remains traceable. These documents are not yet shareable to another doctor through **Sharing & transfers**.

## Chapter 8: End-to-end demonstration

Use synthetic accounts and a non-production database. The following reflects actual current workflows. Medicine catalogue entries and clinical content in this demonstration must be fictional and must not be treated as medical advice.

1. Start from `HMS_mark2` with `streamlit run app.py` and open the printed local URL.
2. Sign in as the bootstrapped Admin. Create an active facility under **Facilities**.
3. Register a Doctor from **Register as doctor** on the sign-in page. Sign in as Admin, open **Doctors**, and approve the pending doctor. Add a specialization in **Specializations** if needed.
4. Under Admin → **Facilities**, create departments, rooms, wards, and beds, then assign the doctor to the hospital/department. Under Admin → **Doctors**, publish the doctor’s schedule and minimum appointment capacity. Sign in as Doctor to view the calendar, record attendance, choose capacity above the minimum, or request leave.
5. Sign in as Admin. Create a nurse in **Accounts** and assign that nurse to a patient. Create a patient account through **Register as patient** if needed.
6. As Patient, choose **Appointments**, select a booking route, choose the doctor/date/slot, enter a reason, and click **Confirm appointment**. Verify the booking in **My appointments**.
7. As Doctor, open **Appointments** and confirm the scheduled appointment appears. The doctor cannot start it until the nurse marks it Ready. The appointment is not a clinical note.
8. As Doctor, use **Nursing tasks** to select the assigned nurse and patient, enter a task/instructions, choose priority, and click **Assign task**.
9. As Nurse, open **My shift**, accept the task, enter an outcome/reason, and save. Update to `in_progress` and then `completed` as appropriate; verify each saved status.
10. As Nurse, open **Record observations**, select the assigned patient and measurement, enter a synthetic value/unit, and click **Record observation**. Confirm it is awaiting clinical review.
11. For the queue demonstration, on the appointment day open **Patient queue**. Click **Verify arrival**, then **Mark ready for doctor**. As Doctor, click **Start consultation** and then **Complete consultation** to demonstrate state changes.
12. Before the consultation, Admin can add fictional catalogue entries under **Medicine catalogue**. As Doctor, use the in-progress appointment's **Clinical report and prescription** section to save a report draft, finalize it, draft a multi-item prescription from the catalogue, and finalize it. Verify prior/final versions remain visible.
13. As Patient, verify finalized documents under **Clinical reports & prescriptions**. Drafts should not appear. As Patient, upload a separate synthetic PDF/image in **Reports**; do not use real patient content.
14. As Admin, review the applicable access/audit stream. Sign out of each role when done.

## Chapter 9: Troubleshooting

| Symptom | Check or action |
|---|---|
| Login page does not load | Confirm Streamlit is still running and open the exact local URL/port from its terminal output. |
| Admin sign-in fails | Check that bootstrap used the same database configuration the app uses. Do not recreate users in the wrong database. |
| Doctor sees pending approval | Admin must approve it from **Doctors**. Until then clinical tools are disabled. |
| No doctors or specialties appear for booking | Ensure the doctor is approved, affiliated with an active hospital facility, has saved a specialization if using **By specialty**, and has a future schedule. |
| No appointment slot is available | Verify doctor schedule/day, select a future date, and account for booked slots and the doctor’s configured appointment duration. End time is exclusive. |
| Appointment absent from nurse queue | Ask the administrator to assign the nurse to the appointment’s doctor queue; patient-care assignment alone does not grant shared appointment queue access. |
| Doctor cannot see a patient’s report/history | Confirm relationship accepted and the patient granted that specific record/category, or confirm an approved transfer/emergency scope. A relationship alone is insufficient. |
| Nurse cannot select a patient or record an observation | Admin must assign that patient to the nurse first. |
| Scanned report has no extracted text | Check Tesseract installation/configuration; extraction is unverified and scanned OCR is optional. |
| Report upload fails | Confirm supported file type/size and writable upload folder; inspect the app’s inline error. |
| Nurse task not visible | Confirm correct nurse assignment and task assignment; refresh **My shift**. Completed/cancelled tasks leave the open list. |
| Need to change or reset a password | Use the sidebar **Change password** flow while signed in, or request a one-time reset under **Password reset**. Local reset token display requires `HMS_LOCAL_TOKEN_DISPLAY=true`; there is no email sender configured. |

## Chapter 10: Current limits and planned work

The current build has working role-based access, patient and doctor registration, admin doctor invitation, doctor approval, password change/reset, patient identity and duplicate review, facility/specialization setup, appointment scheduling, nurse accounts/assignments/tasks, basic observations, patient report uploads, scoped sharing, emergency requests, transfer consent, and audit/access history. Automated tests and manual verification are summarized in [TESTING_SUMMARY.md](TESTING_SUMMARY.md). Known gaps are tracked in [FEATURE_GAPS.md](FEATURE_GAPS.md).

Remaining work: general appointment rescheduling outside approved-leave cases, external hospital exchange (deferred), generated medication schedules/due-dose management, patient account merge, audio capture/transcription/AI scribe service, and trained/validated ML models. Diagnostic technical result entry is text-only and requires doctor verification. Cross-doctor sharing for encounter-authored reports/prescriptions remains pending. Patient identity status/review and duplicate-flag review are available, but neither certifies identity automatically nor merges records. These must not be represented to users as operational features.

The README scope statement has been updated to match the appointment routes currently implemented in the app.

### Screenshots

The current manual capture environment displayed the live app screens for verification but did not provide a supported way to save browser captures into the project. No fabricated screenshots are included. See `docs/screenshots/README.md` for the capture status.
