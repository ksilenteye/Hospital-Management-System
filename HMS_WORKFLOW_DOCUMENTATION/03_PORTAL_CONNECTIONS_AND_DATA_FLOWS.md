# Portal Connections and Data Movement

## Communication mechanism

All portals are Streamlit branches in app.py. UI actions call shared Python services with the current SQLAlchemy Session. Services enforce access, persist ORM rows and may write AuditEvent/Notification. The app commits at the end of rerun. Other portals read shared data later. There are no REST endpoints, webhooks, message bus or separate portal servers. File contents are stored on disk. Notifications do not push to an already-open browser.

## Verified connections

| Source → destination | Action, service and persistence | Result / completion |
|---|---|---|
| Patient → Admin identity review | register_patient creates User + Patient(patient_code, identity pending); review_patient_identity records admin status/note. | Implemented; proof of identity is manual/outside app; identity review is not a booking gate. |
| Doctor → Admin → directory | register_doctor or create_doctor_invitation / accept_doctor_invitation; review_doctor approves; admin separately assigns DoctorWorkplace. | Implemented; invitation token is manually shared/local display, no live email. |
| Patient → Doctor appointment | book_appointment validates active approved doctor, schedule window, leave and conflict, inserts Appointment; creates notifications for doctor/assigned nurses. | Implemented; notifications are database rows. |
| Admin schedule → patient booking | admin_replace_weekly_schedules/admin_set_schedule_exception write schedules; patient slot view and book_appointment use schedule_windows_for_date. | Implemented. |
| Doctor → Patient documents | clinical draft/finalize functions create ClinicalReport/Prescription and version snapshots linked to Appointment. | Finalized documents appear in patient's portal. |
| Doctor/Admin → Nurse | nursing.create_task writes NursingTask linked to patient, nurse and creator; nurse updates status/outcome. | Implemented for active assignment. |
| Nurse → Doctor | health.record_observation creates PatientObservation/version; threshold may create CriticalEscalationEvent/notification; doctor reviews/acknowledges. | Implemented for manual entries; no device feed. |
| Patient → authorized Doctor report | reports.upload_report validates/stores local file, creates MedicalReport and extraction/findings; explicit grant/access predicates permit doctor read/review. | Partial: OCR/parser can fail; accepted extraction is not automatically PatientObservation. |
| Admin → Patient diagnostic → Doctor | Admin configures service/slot, checks in the booking, uploads image/structured/text result and can correct with version history; patient books, views, and grants result-specific access; doctor verifies/releases and may manually run AI inference after an authorization recheck. | Implemented local workflow; no LIS/RIS/device connection. Model inference requires separately supplied verified artifacts. |
| Admin admission → Patient/Doctor/Nurse views | admit_patient, transfer_bed, discharge_patient update Admission/History; each portal's query is scoped. | Implemented operationally; no billing, triage or bed turnover integration. |
| Doctor → Admin emergency governance | request_emergency_access creates request; admin review creates grant with generated DB ID/expiry; disclosure/post-review are logged. | Implemented as approval governance. No self-approval path if admin is unavailable. |
| Doctor ↔ Patient ↔ receiving Doctor transfer | create_transfer, patient consent, receiving doctor resolve_transfer; persists transfer and scoped access. | In-app only, no external hospital exchange. |
| Service → recipient notification | send_notification writes Notification rows; UI lists/marks read. | In-app implemented; EMAIL/SMS branches are mock logs. |

## Disconnected or incomplete paths

- No billing charge from appointments/admissions/diagnostics/prescriptions; no invoice, payment or claim system.
- No pharmacy stock decrement, dispensing or inventory; MedicationAdministration is an administration log only.
- No laboratory analyzer, radiology PACS/RIS, national ID, external hospital, SMTP/SMS gateway, FHIR/HL7 interface.
- AI inference runs through a modular service, not automatically on upload. No trained artifact ships with the repository, so no live prediction is currently available. DenseNet201 and Brain Tumor models remain blocked pending verified labels, evaluation, and artifacts.
- Scribe approved fields remain in ClinicalScribeSession; clinician must manually enter actual clinical report/observation.
- Extracted report candidates require review and are not automatically authoritative observations.
- No background scheduler for reminders or push notification. notify_nurse_task_deadlines is a helper called explicitly, not evidence of a timed worker.
- FacilityRequest model/service exists, but current navigation path is not established; use is UNVERIFIED/legacy.
- Doctor leave approval marks appointments needs_reschedule and notifies patient; patient manually selects a replacement. No automatic transfer without patient action.

“Automatic” means synchronous service persistence after user action. Human approval, identity review, report review, result verification, patient consent, emergency grant, transfer acceptance and replacement-slot choice remain manual.

Evidence: app.py; services/appointments.py, directory.py, operations.py, clinical.py, nursing.py, health.py, reports.py, access.py, notifications.py; model classes in models.py.
