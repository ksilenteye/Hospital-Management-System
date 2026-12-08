# HMS Codebase File Index

Root: `HMS-Mark3/`. Open `app.py` first, then follow the learning roadmap. This index focuses on source files and meaningful entry points.

## Startup and configuration
| File | Purpose | Important names |
|---|---|---|
| `app.py` | Streamlit entry; initializes runtime, authenticates, dispatches, commits/closes | `_runtime`, `main` |
| `hms/config.py` | Environment and `.env` settings | `Settings`, `load_settings` |
| `hms/db.py` | Engine/session, schema init, reference data and additive SQLite updates | `create_engine_from_settings`, `init_db`, `seed_reference_data`, `make_session_factory`, `session_scope`, `CURRENT_SCHEMA_VERSION` |
| `hms/bootstrap.py` | CLI to create initial administrator | module CLI |
| `hms/demo_data.py` | Synthetic demo fixtures | demo-data CLI |

## Shared foundation
| File | Purpose | Important names |
|---|---|---|
| `hms/models.py` | SQLAlchemy tables, enums and relationships | `Base`, `User`, `Patient`, `Doctor`, `Nurse`, `Appointment`, Facility/Ward/Bed, diagnostic and AI entities |
| `hms/security.py` | Argon2 hash/verify and password-strength check | `hash_password`, `verify_password`, `validate_password_strength` |
| `hms/errors.py` | Domain errors shown/handled by application | `HMSError`, `PermissionDenied`, `NotFound`, `ValidationError` |
| `hms/codes.py` | Unique readable codes | `unique_code` |
| `hms/audit.py` | Audit and access-history writes/queries | `log_audit`, `log_access`, query helpers |
| `hms/files.py` | Validate, hash and store uploaded files below configured root | `store_file` |
| `hms/extraction.py` | PDF/image text extraction; OCR may use local Tesseract | `extract_document` |

## Portals and common UI
| File | Purpose | Representative entry/view functions |
|---|---|---|
| `hms/ui/common.py` | Login/register/invitation/reset, session, sidebar clock, cross-portal refresh | `current_user`, `login_register_view`, `sidebar_user`, `_live_clock`, `_cross_portal_update_watcher` |
| `hms/ui/admin.py` | Facilities, schedules, staffing, admissions, diagnostics, privacy, audit | `render_admin`, `_facilities`, `_operations_calendar`, `_admissions`, `_diagnostics`, `_doctors`, `_accounts` |
| `hms/ui/doctor.py` | Consultation, records, schedule, inpatient, scribe and AI views | `render_doctor`, `_doctor_overview`, `_doctor_appointments`, `_consultation_workspace`, `_patients`, `_clinical_scribe_mock`, `_ai_diagnostic_assistant` |
| `hms/ui/nurse.py` | Assigned queue, observations, medication log, handover, notifications | `render_nurse`, `_medication_administration`, `_shift_handovers` |
| `hms/ui/patient.py` | Appointments, diagnostics, reports, history, sharing, admissions | `render_patient`, `_appointments`, `_diagnostic_tests`, `_reports`, `_history`, `_sharing` |

## Services
| File | Responsibility | Representative functions |
|---|---|---|
| `hms/services/auth.py` | Registration, authentication, role/account guards | `register_patient`, `register_doctor`, `authenticate`, `require_admin`, `require_approved_doctor` |
| `hms/services/accounts.py` | Doctor invitation, reset, identity/duplicate reviews | `create_doctor_invitation`, invitation/reset functions, `review_patient_identity` |
| `hms/services/access.py` | Relationships, grants, record visibility, emergency access | `can_view_*`, `grant_report_access`, emergency request/review functions |
| `hms/services/appointments.py` | Booking, listing and leave-affected appointment alternatives | `book_appointment`, `leave_rebooking_options`, `change_leave_affected_appointment` |
| `hms/services/directory.py` | Facilities/workplaces, schedules, exceptions, capacity and attendance | `schedule_windows_for_date`, `admin_replace_weekly_schedules`, `admin_set_schedule_exception` |
| `hms/services/operations.py` | Rooms, leave, rounds, admissions/beds, diagnostic setup/referral/booking, privacy | `issue_diagnostic_referral`, `book_diagnostic`, operational functions |
| `hms/services/clinical.py` | Clinical report/prescription drafts, finalization, versioning/amendments | report and prescription operations |
| `hms/services/health.py` | History, observations, units, versions and critical escalation | history/observation functions |
| `hms/services/nursing.py` | Nurse assignment, patient assignment, task types/tasks | `assign_nurse_to_doctor`, `create_task`, `assign_patient` |
| `hms/services/diagnostics.py` | Result validation/versioning/access/model registry | `save_result`, `doctor_accessible_results`, `read_result_image`, `set_model_active` |
| `hms/services/diagnostic_ai.py` | Explicit analysis and doctor review | `run_analysis`, `save_doctor_review` |
| `hms/services/reports.py` | Medical report upload, extraction and duplicate/review process | `upload_report`, `_process_report` |
| `hms/services/notifications.py` | In-app notification creation/deduplication | notification helpers |
| `hms/services/handovers.py` | Nurse handover persistence | handover functions |
| `hms/services/medication.py` | Medication administration event logging | medication functions |
| `hms/services/sensitivity.py` | Sensitivity and scoped grants | permission helpers |
| `hms/services/scribe.py` | Consent-gated manual scribe session/extraction | scribe helpers |

## ML and AI
| File | Purpose | Status |
|---|---|---|
| `hms/ml/specs.py` | Task definitions, candidate models and input validation | Task specs/scaffold |
| `hms/ml/tabular.py` | Preprocessing, candidate comparisons, CV/grid search, optional PCA, metrics and optional export | Research helper; not called from app runtime path found |
| `hms/ml/inference.py` | Artifact-backed image/tabular prediction adapters and explanation helpers | Runtime adapter gated on usable active artifact |
| `hms/ml/images.py` | Image/model support routines | Check callers before extending |
| `hms/ml/clinical_notes.py` | Clinical tokenizer adapter hook | Scaffold, not transcription system |

## Project documentation and tests
- `README.md`, `FEATURE_MAP.md`, `IMPLEMENTATION_CHECKLIST.md`, `IMPLEMENTATION_PLAN.md` summarize scope; source is authoritative if a statement differs.
- `docs/HMS_USER_OPERATION_GUIDE.md`, `docs/DIAGNOSTIC_AI_INTEGRATION.md`, `docs/ML_RESEARCH_PLAN.md`, `docs/DEMO_DATA.md` provide user/research detail.
- `tests/` includes focused suites for access/migrations, accounts/auth, appointments, clinical authoring, emergency/transfers, facilities/availability, ML scaffolds, nursing, observations, reports and remaining workflows.

## Search examples
```powershell
rg -n "def book_appointment|schedule_windows_for_date" hms
rg -n "class (Appointment|DiagnosticResult|AIAnalysis)" hms/models.py
rg -n "run_analysis|save_doctor_review" hms
```
