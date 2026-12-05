# Portal Feature Distribution and Role Boundaries

## Authentication surface

hms/ui/common.py presents sign-in, patient registration, doctor self-registration, invitation acceptance and password reset. An invite query parameter opens a focused doctor password setup view showing name, username and Doctor Code. Acceptance does not grant clinical access; admin approval is still required. Shared sidebar exposes password change and sign-out. app.py dispatches after session user ID/auth_version validation.

## Administrator portal

Navigation is in hms/ui/admin.py:69-116.

| Module | Actual capability | Boundary |
|---|---|---|
| Overview | Counts patients, doctors, nurses, appointments, pending requests, admissions, doctor approvals; recent audit events | Aggregate view, not a clinical chart. |
| Facilities | Create/deactivate facilities; departments, rooms, wards, beds; assign doctor workplaces/departments | Deactivation sets associated DoctorWorkplace rows inactive, so the workplace assignment may remain visible in the facility map but is labeled inactive. Active facility/workplace affects directory and booking. |
| Operations & calendar | Staff calendar, room assignment, weekly schedules/exceptions, leave review, ward rounds | Admin publishes schedules; room is consultation location. |
| Admissions | Admit, transfer beds, discharge with summary/history | Scoped clinical reads are elsewhere. |
| Diagnostics | Configure lab/imaging services and slots; check patients in; upload images or structured/manual readings; correct results with version history | Doctor verifies/releases and may explicitly trigger AI analysis of a patient-authorized completed result; no instrument interface. |
| Privacy requests | Review patient requests and record outcome/note | Some approved revocation requests revoke relationship/grants. |
| Doctors | Approve/reject doctors, create invitations, manage account status | Accepted invitation remains pending until approval. |
| Accounts | Create nurses, assign patients, create nursing tasks | No nurse invitation/approval workflow found. |
| Patient identity & duplicates | Review identity status; flag and resolve candidate duplicates | Human review; no automatic master-patient merge. |
| Medicine catalogue | Add/deactivate catalogue entries | No inventory/dispensing. |
| Nursing task types | Add/deactivate category/name choices | Types are labels, not executable tasks. |
| Specializations | Manage reference catalog | Doctor can select specialties. |
| Emergency requests | Approve/reject bounded access; record disclosure and post-access review | No doctor self-approval when admin is absent. |
| Audit | Query audit/access history | Stored in app database. |

## Doctor portal

Navigation is in hms/ui/doctor.py:99-136. Unapproved doctor sees pending status and disabled clinical tools.

| Module | Capability and restrictions |
|---|---|
| Profile & assigned workplace | Edit profile/specialties and capacity within configured minimum; facility assignment is admin-managed. |
| Calendar & attendance | View published schedule, check in/out, request leave; cannot publish own schedule. |
| Patients | Search authorized patient identifiers, request access and read permitted records. |
| Observations & reports | Review observations, request corrections, author clinical entries/reports/prescriptions, upload/review reports where permitted. |
| Appointments | View own appointments, progress encounter, complete/cancel; authoring is encounter-bound. |
| Calendar & diagnostics | View clinical calendar, issue referrals, access patient-authorized results, verify/release, manually request AI analysis, and record an independent review. |
| Inpatient care | View admissions where assigned as treating doctor. |
| Clinical scribe (mock) | Record consent, enter transcript text, approve extracted labeled fields; no audio/ASR. |
| Nursing tasks | Assign a task to nurse-patient assignment. |
| Emergency access | Request defined scope, use approved grant, disclose and submit post-review. |
| Transfers | In-app patient transfer with patient consent and receiving-doctor action; not external hospital exchange. |

## Nurse portal

Navigation in hms/ui/nurse.py:19-34. Tabs: My shift, Patient queue, Record observations, Medication administration, Shift handover, Notifications, Inpatient patients.

- My shift: assigned task list; update accepted/in_progress/completed/delayed/cancelled and outcome.
- Queue: assigned patients' same-day appointments; booked → arrived → ready, or ready → no_show. Ready triggers an in-app doctor notice.
- Observations: record supported measurements for assigned patient; entries have nurse source and can be reviewed by clinicians.
- Medication: view finalized prescriptions for assigned patients and record administration outcome/dose/route/response/reason. No medication-time schedule.
- Handover: create handover with care summary, task/observation IDs and notes; recipient acknowledges.
- Notifications: read/mark notices. Inpatient patients: assigned active admissions only.

## Patient portal

Navigation in hms/ui/patient.py:53-102.

- Profile: edit own demographic/contact fields.
- Appointments: browse doctors/specialties/slots, book/cancel and choose replacement after approved leave.
- Admissions: view own admissions.
- Diagnostic Tests: book configured slots/referrals, view results, and manage result-specific doctor access permissions.
- Health measurements / History panels: enter and view personal measurements/history.
- Reports: upload own file, set sensitivity, grant access, inspect extraction/duplicate state.
- Clinical reports & prescriptions: view finalized documents released to patient.
- Doctors & facilities: public active directory.
- Sharing & transfers: relationship, record grants, transfer consent and privacy request controls.
- Emergency history and Access History & Disclosures: view available access history.

## Overlaps and inconsistencies

Appointments are shared: patient creates/cancels/reschedules, nurse handles queue status, doctor handles encounter state, admin assigns rooms/views calendar. Admin authors schedules; doctor controls capacity above a minimum and marks attendance/requests leave. Admin and doctor can both create nursing tasks. Admin checks in and enters diagnostic results; authorized doctor verifies/releases; patient reads results and controls doctor access. AI runs only after a doctor selects an authorized result and confirms. MedicalReport is a patient-uploaded file; ClinicalReport is an encounter document. Admin's operation role is not universal clinical access. Patient-entered history is not clinician-verified by default.

Evidence: renderer functions above plus service guards in auth.py, access.py, operations.py, nursing.py and reports.py. See 08_EVIDENCE_INDEX.md.
