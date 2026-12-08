# HMS Codebase Learning Roadmap

This order follows the actual execution path: entry → configuration/database → session/authentication → role UI → services → models/persistence → files/diagnostics → optional ML → audit/refresh. Follow a workflow, not every line of every file.

| # | Open | Why now / what to understand | Read next |
|---:|---|---|---|
| 1 | `app.py` | Entry point; `_runtime`, `main`, session cleanup, role dispatch | `hms/config.py`, `hms/db.py` |
| 2 | `hms/config.py` | Settings, dotenv/environment, DB/upload/model locations | `hms/db.py` |
| 3 | `hms/db.py` | Engine, SQLite FK pragma, `create_all`, seeds and additive upgrades; schema version 16 is not a full migration system | `hms/models.py` |
| 4 | `hms/models.py` | ORM, enums, profiles, appointments, facilities, access, diagnostics and AI entities | `hms/services/auth.py` |
| 5 | `hms/ui/common.py`, `services/auth.py`, `security.py` | Login, registration, Argon2, session-version invalidation, role guards | Portal entry points |
| 6 | `hms/ui/admin.py`, `services/directory.py`, `operations.py` | Facilities, rooms, schedules, leave, wards, diagnostics and oversight | Patient booking UI |
| 7 | `hms/ui/patient.py`, `services/appointments.py` | Offered slots versus server-side validation; seven-day limit and schedule rules | `directory.py`, appointment model |
| 8 | `hms/ui/doctor.py`, `services/clinical.py`, `access.py` | Consultation, clinical documents and scoped record access | `health.py`, diagnostic services |
| 9 | `hms/ui/nurse.py`, `services/nursing.py`, `health.py` | Queue assignment, tasks, observations and handover | `medication.py`, models |
| 10 | `operations.py`, `diagnostics.py` | Diagnostic service/slot/referral/booking/result lifecycle | Admin, Patient and Doctor diagnostic views |
| 11 | `files.py`, `extraction.py`, `services/reports.py` | Safe file storage, PDF/OCR, extraction and review state | Patient report view |
| 12 | `diagnostic_ai.py`, `ml/specs.py`, `ml/inference.py`, `ml/tabular.py` | Separate research from artifact-backed runtime prediction | Doctor AI view |
| 13 | `audit.py`, notifications, `ui/common.py` | Accountability, in-app alerts and two-second SQLite polling | Focused tests |
| 14 | `tests/test_*.py` | Selected expected behavior and edge cases | Change-specific tests |

## Why this sequence
Start with the process and shared data shape before learning a single portal. Then trace what the user can do into service-layer enforcement and persistent records. Read diagnostics before AI because AI consumes an authorized diagnostic result; read access control before interpreting what a doctor can see. Tests are useful last as executable examples, but they do not establish clinical readiness.

## Checkpoint questions
1. Where does the database session open and close? Which role renderer is called?
2. How does changing `User.session_version` affect a previously signed-in session?
3. Who publishes doctor availability, and where does booking revalidate a slot?
4. Why is a doctor-patient relationship different from a report-specific permission?
5. What is the difference between a diagnostic result and its version history?
6. What specific artifact and registry checks must pass for inference?
7. Which code paths need updates when an ORM field changes?

## Recommended study sessions
| Session | Files in reading order | Objective / checkpoint |
|---|---|---|
| 1. Startup | `app.py`, `config.py`, `db.py` | Draw settings → engine/session → role dispatch. |
| 2. Database | `models.py`, `db.py` | Explain one declared FK and how an old DB gets additive columns. |
| 3. Identity | `ui/common.py`, `services/auth.py`, `security.py` | Trace login; explain Argon2 and session invalidation. |
| 4. Admin setup | `ui/admin.py`, `directory.py`, `operations.py` | Explain facilities, schedules, rooms, wards and diagnostic setup. |
| 5. Patient | `ui/patient.py`, `appointments.py`, `reports.py` | Trace appointment booking and report upload. |
| 6. Doctor | `ui/doctor.py`, `clinical.py`, `access.py` | Trace consultation and authorized record access. |
| 7. Nurse | `ui/nurse.py`, `nursing.py`, `health.py`, `medication.py` | Explain assigned queue and nursing records. |
| 8. Diagnostics | `operations.py`, `diagnostics.py`, related portal views | Trace a slot through result verification/release. |
| 9. Privacy | `access.py`, `sensitivity.py`, `audit.py` | Explain scoped grants and access events. |
| 10. AI | `diagnostic_ai.py`, `ml/*`, Doctor UI | Distinguish scaffold, artifact, inference and review. |

## Practice loop
For each session, (1) pick one user action, (2) find the UI function, (3) follow its service calls, (4) identify ORM objects read/written, (5) locate permissions and audit, (6) inspect a relevant test, and (7) explain where failure is shown. Avoid changing data or source while still mapping the workflow.
