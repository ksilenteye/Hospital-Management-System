# HMS_mark2: Current System Overview

## Scope

This describes the current checkout after the diagnostic AI integration. “Implemented” means UI, service logic and persistence exist; “partial” means a workflow exists but automation/integration is absent; “unverified” means the repository does not establish the behavior.

## System at a glance

HMS_mark2 is a local, single-process Streamlit application with four roles: administrator, doctor, nurse and patient. Streamlit pages call Python service functions in-process; services use SQLAlchemy against the configured database. The default database is SQLite at data/hms.db. Uploaded report files are kept in a local directory and referenced by database rows. No REST API or separate portal server was found.

Entry point: app.py. _runtime() loads settings, creates directories, calls init_db(), creates a session factory and may bootstrap an admin from environment settings. main() resolves the signed-in user and dispatches to the relevant role renderer. Each rerun opens a SQLAlchemy session and commits/closes it. The portals share database state rather than exchanging HTTP messages.

## Roles and portals

| Role | Main responsibilities | Boundary |
|---|---|---|
| Patient | Own profile, appointments, self-entered history/measurements, diagnostic bookings, report uploads, access/sharing, admissions and released-result views | Own patient record only; cannot browse other patients. |
| Doctor | Attendance/leave, authorized patient records, consultations, reports/prescriptions, observations, referrals, nursing tasks, transfers and emergency access requests | Clinical features require admin approval; patient/record access is scoped. |
| Nurse | Assigned queue/tasks, observations, medication administration log, handover, notifications and assigned inpatient views | Active NurseAssignment scopes patient access. |
| Administrator | Facilities, staff, schedules, rooms, wards/beds, diagnostics setup, account/identity/access reviews and audit | Admin is operational and does not receive unrestricted clinical browsing access. |

No separate receptionist, pharmacist, laboratory technologist, radiologist, finance, or external hospital portal was found.

## Architecture and data storage

Presentation lives in hms/ui/{common,admin,doctor,nurse,patient}.py. Authentication/authorization is in hms/services/auth.py, accounts.py and security.py. Business logic is in hms/services/*.py. SQLAlchemy models are in hms/models.py; startup and additive migration logic are in hms/db.py (schema marker 15). There is no message broker or external HMS API. Email/SMS notification branches log mock sends. Optional OCR uses local libraries/Tesseract. The Doctor Portal has a manual, permission-checked AI inference workflow with lazy local artifact loading, but no trained artifacts ship with this project, so live predictions are unavailable.

## How information becomes visible

Services validate role/ownership, mutate ORM rows and sometimes add audit/notification rows. Streamlit commits when the request finishes. Other portals read those shared rows on their next rerun/refresh. This is persistent cross-portal data, not real-time push. File bytes are stored separately from metadata.

Patient-doctor relationship is distinct from per-record grants and emergency access. Nurse access is assignment-based. Clinical reports and prescriptions link to appointments; patient-uploaded MedicalReport files are a different record type with sensitivity and grants. Admin's operational role does not automatically authorize clinical chart reads.

## End-to-end paths and limitations

Connected paths include account creation/approval, patient appointments to doctor encounters, final clinical documents to patient view, doctor tasks to assigned nurses, nurse observations to doctor review/escalation, patient uploads through local extraction and authorized doctor access, admissions, diagnostic booking/check-in/result history and permissions, manually requested AI analysis and doctor review, and emergency access governance. Facility deactivation marks associated doctor workplace assignments inactive. The admin facility map can still list those assignment records, labeled inactive; this display is not evidence of an active workplace.

Missing or partial areas: no billing/payments/claims, inventory or dispensing; no external hospital, lab, PACS, SMTP or SMS gateway; scribe is supplied-text extraction rather than audio transcription; OCR findings require human review; no trained diagnostic model artifacts are available, and DenseNet/Brain Tumor candidates remain gated; notifications do not push live to an already-open browser; doctor leave requires the patient to choose a replacement. Existing SQLite files can require schema migration. A previous project note describes a stale database missing appointments.ends_at; current model and migration code include the field, but every database file is not runtime-certified here.

## Evidence

Primary evidence is app.py, hms/ui/*, hms/services/*, hms/models.py and hms/db.py. Function anchors are listed in 08_EVIDENCE_INDEX.md.
