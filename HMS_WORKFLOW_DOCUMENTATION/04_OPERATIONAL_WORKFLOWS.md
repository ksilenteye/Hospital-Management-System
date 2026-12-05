# Chronological Operational Workflows

These flows describe current implementation only. Manual steps are not implied to be automatic.

## Patient registration and identity review

1. Visitor submits name, email, optional phone and password in common.py.
2. auth.register_patient normalizes email, validates fields/password, checks uniqueness and hashes password.
3. It creates active User and Patient with generated patient_code and identity_status=pending; an audit event is recorded.
4. The UI signs patient in immediately. Patient can use own portal.
5. Admin may review identity status/note through accounts.review_patient_identity. Real-world proof collection is outside this code; review does not gate booking.

## Doctor registration, invitation and approval

Self-registration creates pending User/Doctor and generated doctor_code, then signs in with clinical tools disabled. Alternatively, admin creates invitation; token is hashed in storage and shown for manual sharing. Invitee opens ?invite=..., sees name/username, sets password, and accepts. Account remains pending. Admin reviews with auth.review_doctor. Doctor must then receive an active workplace and schedule before patients can book.

## Nurse creation and assignment

Admin creates nurse credentials/profile via nursing.create_nurse, assigns patient via assign_patient, then admin or doctor creates task for assignment. Nurse sees only assigned patient/tasks. No nurse invite approval lifecycle was found.

## Login and role routing

auth.authenticate normalizes email, verifies password hash, rejects suspended/rejected account, updates last_login_at and audit. UI stores user_id/auth_version in Streamlit state. current_user reloads the row and clears state on version mismatch. app.main dispatches by Role; protected services repeat authorization checks.

## Schedule, attendance and leave

1. Admin assigns doctor to facility/department and publishes weekly schedule/date exceptions.
2. Doctor views schedule, checks in/out, sets capacity subject to minimum, or submits leave request.
3. Admin reviews leave. Approval marks overlapping future booked Appointment rows needs_reschedule and creates patient notification rows.
4. Patient sees affected appointment and manually selects candidate: same doctor future slot or another doctor at the original time.
5. change_leave_affected_appointment revalidates, updates existing appointment, clears room/leave marker and notifies selected doctor.

No live push or automatic appointment transfer; no code evidence of nurse phone follow-up. Patient action is required.

## Appointment booking and consultation

1. Patient selects route, specialty/doctor/date/slot.
2. UI derives windows from admin-published schedule and active workplace.
3. book_appointment validates active approved doctor, future slot alignment, schedule, approved leave and conflicts.
4. Service inserts Appointment (start/end/type/reason), audit event, and in-app notices to doctor and active assigned nurses.
5. Nurse may move booked → arrived → ready or ready → no_show. Ready notifies doctor.
6. Doctor moves ready → in_progress, authors report/prescription drafts, finalizes them and may complete appointment.
7. Patient reads finalized documents.

## Clinical report and prescription

Doctor selects own encounter; clinical._doctor_encounter checks approved doctor and appointment ownership. Draft save creates parent plus version snapshot; edits add versions. Finalization validates required content and records finalized status/time. Patient-facing query exposes finalized documents. Prescription version snapshots catalogue entries. Assigned nurse can record MedicationAdministration against finalized order.

Missing downstream: pharmacy dispensing, stock, refill, claims and billing.

## Nursing tasks, observations and critical alerts

Admin configures task-type labels; admin/doctor creates task for nurse-patient assignment. Nurse updates status/outcome. Nurse records supported observation for assigned patient; health.record_observation validates data/unit, stores source and version. Configured critical threshold creates escalation event/notice; doctor sees banner and records digital/verbal acknowledgment. Clinician review/correction are separate actions. No device feed or continuous monitoring.

## Patient report upload and review

Patient selects type/sensitivity/file. reports.upload_report validates file/MIME/size and stores randomized safe filename under patient upload directory; MedicalReport stores metadata. _process_report extracts PDF text or optionally OCRs supported images/PDF pages; parser stores findings and processing status. Duplicate candidates can be manually reviewed. Patient may grant a doctor access. Doctor access predicates are checked before reading/review. Accepted extraction is not automatically inserted into PatientObservation.

## Diagnostics

Admin creates laboratory/imaging service and future slot/capacity. Doctor may issue referral for active patient relationship. Patient books slot, and required referral must match patient/service. Service increments reserved_count and creates DiagnosticBooking. Admin checks in the patient, advances the simulated service status, then uploads an image, enters structured lab readings, or records text. Corrections preserve the prior result version and audit event. The patient sees diagnostic history and manages per-result doctor permissions. Authorized doctor verifies/releases as applicable and may explicitly request an analysis; the service rechecks relationship and consent immediately before inference. Doctor review is stored separately and never turns an AI output into a diagnosis. No specimen, analyzer, LIS/RIS, PACS or coded result integration. No trained model artifacts ship with this copy.

## Admission and discharge

Admin creates facility/ward/bed, admits patient to available bed with reason and optional treating doctor, transfers to active empty bed or discharges with summary. AdmissionHistory records actions. Patient sees own admission; doctor reads treating-doctor assignments; nurse reads active assignments. This is not an emergency triage workflow.

## Emergency access governance

Approved doctor chooses patient, provides reason/urgency/context and bounded scope. access.request_emergency_access creates pending request/audit. Admin approves/rejects; approval creates EmergencyAccessGrant with database-generated primary key and expiry, scope no broader than requested. Doctor/admin records disclosure within scope. Doctor submits post-access review; admin reviews. Patient can inspect available emergency history. When admin is unavailable UI points to local procedure outside app; no self-approval bypass. This is not emergency department treatment.

## Patient transfer

Doctor initiates in-app transfer with receiving doctor and requested items. Patient consent and receiving doctor acceptance are separate. Acceptance establishes scoped access. This does not exchange data with an external hospital.

## Password reset and account state

User submits email; eligible reset token is created and expiry/use checked. No outbound email integration was found; local token display may be enabled. Password change requires current password and increments session_version; admin status change also increments it, invalidating prior sessions.

## Billing and follow-up

No invoice, payment, claims, refund or ledger workflow found. Completed appointment does not create a follow-up schedule/message. Any follow-up outside available notification rows is manual/unverified.
