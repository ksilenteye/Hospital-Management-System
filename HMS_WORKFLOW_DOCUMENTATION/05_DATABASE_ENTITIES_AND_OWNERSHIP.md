# Database Entities, Relationships, and Ownership

## Database conventions

ORM classes are in hms/models.py. SchemaVersion tracks migration marker 15 (hms/db.py). init_db uses SQLAlchemy create_all, additive SQLite migrations and seed data. Default DB is SQLite; behavior on alternate SQLAlchemy URLs should not be assumed identical. Uploaded file bytes are external filesystem objects; DB rows store metadata/path.

## Entity groups and portal ownership

| Domain | Entities | Main writers/readers |
|---|---|---|
| Identity | User, Patient, Doctor, Nurse, StaffInvitation, PasswordResetToken | Auth creates accounts; admin approves doctors/status; each account sees own permitted profile. Patient/Doctor have unique user_id; nurse tied by user_id. |
| Identity review | PatientDuplicateReview | Admin flags/resolves candidates; no automatic merge established. |
| Facilities | HealthcareFacility, Department, FacilityRoom, DoctorWorkplace, FacilityRequest, Specialization, DoctorSpecialization | Admin creates/assigns; doctors/patients read active directory. FacilityRequest current UI use is UNVERIFIED. |
| Appointment | DoctorSchedule, DoctorScheduleException, DoctorAvailability, DoctorAttendance, DoctorLeave, Appointment, WardRoundVisit | Admin publishes schedules/rooms; doctor checks in/requests leave/sets capacity; patient books/cancels/reschedules; nurse advances queue; doctor manages encounter state. |
| Clinical | ClinicalReport, ClinicalReportVersion, Prescription, PrescriptionVersion, MedicationCatalogueItem, MedicationAdministration | Doctor authors/finalizes; patient reads finalized documents; nurse logs administration; admin manages catalogue. |
| History/observation | ClinicalEntry, ClinicalEntryAccessGrant, ObservationType, PatientObservation, ObservationVersion, ObservationAccessGrant, CorrectionRequest, CriticalEscalationEvent, ClinicalAcknowledgement | Patient enters own history/measurements; nurse records assigned observations; doctor reviews/corrects/acknowledges. |
| Uploaded report | MedicalReport, ReportAccessGrant, ReportExtraction, ReportObservation, ReportReviewHistory, ReportDuplicateCandidate, CanonicalReassignmentHistory | Patient owns upload; local extraction writes findings; authorized doctor reviews; bytes remain on disk. |
| Nursing | NurseAssignment, NursingTaskType, NursingTask, ShiftHandover | Admin assigns patient/type; admin/doctor creates task; nurse updates task/handover/administration. |
| Inpatient | Ward, Bed, Admission, AdmissionHistory | Admin operates bed/admission; patient, assigned doctor and assigned nurse have limited reads. |
| Diagnostics | DiagnosticService, DiagnosticSlot, DiagnosticReferral, DiagnosticBooking, DiagnosticResult, DiagnosticResultVersion, DiagnosticResultAccessGrant | Admin configures/checks in/uploads/corrects; doctor refers/verifies/releases and controls a manual AI run; patient books/views and grants/revokes access. |
| Diagnostic AI | AIModelRegistry, AIAnalysis, AIPrediction, AIDoctorReview | Artifact registry and versioned analysis/prediction/review; overlay file paths are private uploads; analysis history remains subject to current access permission. |
| Privacy/security | DoctorPatientAccess, AccessRequest, AccessHistory, record grant classes, RestrictedRecordAccess, PrivacyRequest, PatientLegalProxy | Patient/doctor request/share/revoke; admin reviews designated requests; services enforce record permissions. |
| Emergency/transfer | EmergencyAccessRequest, EmergencyAccessGrant, EmergencyDisclosure, EmergencyPostReview, EmergencyInvestigation, PatientTransfer, PatientTransferItem | Doctor requests/uses grant; admin approves/reviews; transfer involves patient and receiving doctor. |
| Messaging/audit | Notification, AuditEvent, ScribeAuditEvent | Services write; recipient reads own notice; admin sees selected audit views. |
| Scribe mock | ScribeConsent, ClinicalScribeSession, ScribeAuditEvent | Doctor consents and enters supplied transcript; approved fields remain in session unless manually re-entered. |

## Main foreign-key relationships

~~~text
User 1—1 Patient / Doctor / Nurse
Patient 1—* Appointment *—1 Doctor
Appointment 1—* ClinicalReport 1—* ClinicalReportVersion
Appointment 1—* Prescription 1—* PrescriptionVersion
Prescription/Version 1—* MedicationAdministration
HealthcareFacility 1—* Department / FacilityRoom / Ward
Doctor 1—* DoctorWorkplace *—1 HealthcareFacility; workplace optionally references Department
Ward 1—* Bed 1—* Admission; Admission 1—* AdmissionHistory
Patient 1—* MedicalReport / PatientObservation / ClinicalEntry / DiagnosticBooking / Admission
Nurse(User) + Patient 1—* NurseAssignment; assignment scopes task and nurse access
DiagnosticService 1—* DiagnosticSlot; Slot 1—* DiagnosticBooking 1—0/1 DiagnosticResult
~~~

## Modeling caveats

- Appointment.room_id references FacilityRoom; Appointment does not directly reference facility/workplace. Room assignment service validates doctor workplace/facility compatibility.
- Ward.facility_id and Bed.ward_id form facility → ward → bed. Admission points to bed. Active bed occupancy is enforced in service logic, not a dedicated occupancy table.
- Doctor.department is legacy/free-text while DoctorWorkplace.department_id is normalized; synchronization is not guaranteed.
- MedicalReport (patient uploaded file) differs from ClinicalReport (doctor encounter document).
- Report/observation/clinical-entry grants and RestrictedRecordAccess are distinct access systems.
- ShiftHandover task/observation lists are JSON ID arrays, not normalized relations.
- ClinicalAcknowledgement and Notification entity_type/entity_id are polymorphic references without FK to every target table.
- ReportObservation is an extraction candidate, not PatientObservation.
- EmergencyAccessGrant.id is generated at approval; no separate external “report code” field was established.
- No invoice, payment, claim, inventory, specimen, analyzer or external organization tables were found.

## Data access boundaries

Patient is owner of personal records. Doctor reads are controlled by relationship, explicit grant, sensitivity, or approved emergency scope. Nurse reads are assignment-scoped. Admin has broad operational functions but some services explicitly deny admin clinical browsing. These rules are service-level, not just UI hiding.

Evidence: models.py, db.py, services/access.py, health.py, reports.py, operations.py, nursing.py and medication.py. Exact anchors in 08_EVIDENCE_INDEX.md.
