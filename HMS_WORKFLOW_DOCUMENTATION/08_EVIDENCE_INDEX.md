# Evidence Index

This index links conclusions to current source. Line numbers can shift; function/class names are stable anchors. No API endpoints were found: the application uses Streamlit UI and direct service calls.

## Entry point, config and database

| Path | Evidence |
|---|---|
| app.py | _runtime: settings, dirs, init_db, sessions, optional bootstrap; main: session lifecycle and role dispatch. |
| hms/config.py | Settings/load_settings: SQLite default, upload directory, optional Tesseract, bootstrap admin and local token display. |
| hms/db.py | CURRENT_SCHEMA_VERSION=15; engine, AI model seed data, additive migration, init_db and session factory. |
| hms/models.py | ORM entities, enums, keys, relationships. SchemaVersion/User near lines 119-148. |
| hms/security.py | Password hash, verify and strength functions. |

## UI and authentication

| Path | Evidence |
|---|---|
| hms/ui/common.py | current_user; login_register_view; patient/doctor registration; invitation/password reset; _doctor_invitation_page; sidebar_user. |
| hms/ui/admin.py | render_admin navigation; facilities, scheduling, admissions, diagnostics, privacy, doctors, accounts, identity, medicines, task types, emergency and audit renderers. |
| hms/ui/doctor.py | render_doctor approval gate; profile, schedule, patient, clinical, appointment, diagnostic AI assistant, inpatient, scribe, task, emergency and transfer renderers. |
| hms/ui/nurse.py | render_nurse; queue, task status, observation, medication, handover, notification and inpatient views. |
| hms/ui/patient.py | render_patient; profile, appointments, admissions, diagnostics, measurement/history, reports, documents, directory, sharing, emergency/access history. |
| hms/services/auth.py | require_roles/admin/approved_doctor/patient; register_patient/register_doctor/bootstrap_admin/authenticate/account status/review_doctor. |
| hms/services/accounts.py | Invitation creation/acceptance; reset/change password; patient identity and duplicate review. |

## Scheduling and clinical operations

| Path | Evidence |
|---|---|
| hms/services/appointments.py | book_appointment; leave_rebooking_options; change_leave_affected_appointment; list/update appointment. |
| hms/services/directory.py | Facility/status, departments/workplaces, schedule windows/templates/exceptions, attendance, capacity, directory. |
| hms/services/operations.py | Leave/review, ward rounds, room assignment, staff calendar, wards/beds/admissions, diagnostics and privacy requests. |
| hms/services/diagnostics.py | Diagnostic booking transitions, result upload/correction/versioning, patient result access grants, doctor authorization, image access and model registry activation. |
| hms/services/diagnostic_ai.py | Model compatibility, manual analysis lifecycle, permission rechecks, prediction and review history, overlay authorization. |
| hms/ml/inference.py | Lazy artifact loading, diabetes schema checks, image preprocessing, inference normalization, SHAP/global attribution and optional Grad-CAM. |
| hms/services/clinical.py | Encounter ownership; report and prescription draft versions/finalization; catalogue; patient finalized documents. |
| hms/services/nursing.py | Task types, nurse creation, assignments, task creation/status updates. |
| hms/services/medication.py | Assigned-patient prescription listing and administration records. |
| hms/services/handovers.py | Assignment-checked handover creation/list/acknowledgment. |
| hms/services/health.py | History and observations; canonical units, validation, review/correction, escalation and acknowledgment. |

## Reports, privacy and access

| Path | Evidence |
|---|---|
| hms/services/reports.py | Upload/storage processing, extraction/duplicates, review, byte read permission, patient report list. |
| hms/files.py | MIME sniffing, upload validation, safe names, local storage. |
| hms/extraction.py | PDF text, optional OCR, parsing and extract_document. |
| hms/services/access.py | Relationships, explicit grants, access predicates, emergency requests/reviews/disclosure/post-review, transfers and proxies. |
| hms/services/sensitivity.py | Sensitivity and purpose/duration restricted access. |

## Notifications, scribe and ML

| Path | Evidence |
|---|---|
| hms/services/notifications.py | send_notification writes in-app rows; EMAIL/SMS branches only log mock sends; read helpers and explicit nurse deadline helper. |
| hms/audit.py | log_audit and access/audit query functions. |
| hms/services/scribe.py | Consent, start/stop mock, labeled extraction, doctor approval; audio action logs unavailable. |
| hms/ml/specs.py | Research task specs for note extraction, chest X-ray, heart disease/failure, diabetes, CKD and liver disease. |
| hms/ml/tabular.py | Optional evaluation pipeline, preprocessing and optional PCA; not wired to clinical UI. |
| hms/ml/images.py | Research image backbone constructors and preprocessing plan; separate from artifact-backed inference adapter. |
| hms/ml/clinical_notes.py | Optional local tokenizer helper; no live transcription workflow. |

## Secondary documentation and tests

| Path | Evidence role |
|---|---|
| README.md | Setup/configuration and stated DB behavior; source remains primary. |
| docs/HMS_USER_OPERATION_GUIDE.md | User-facing terminology, not proof by itself. |
| docs/TESTING_SUMMARY.md | Says last full test predates recent schedule/leave changes; records compile/import/startup checks and no full-suite rerun for that revision. |
| tests/ | Targeted behavior evidence for auth, appointments, access, migrations, nursing, reports, facilities, emergency transfers and other flows; test existence alone is not deployment evidence. |

## Absent components from this checkout

Repository search found no FastAPI/Flask route layer, external API endpoint definitions, billing/payment models, live SMTP/SMS SDK integration, lab instrument/PACS adapter or trained model artifacts. AI inference is invoked through a permission-checked service from the Doctor Portal; this is not a public API endpoint. This is a finding about this repository only, not external services beyond it.
