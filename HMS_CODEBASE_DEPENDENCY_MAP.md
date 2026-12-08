# HMS Codebase Dependency Map

This is a focused source-verified map, not a generated full import graph. Search the current call sites before changing a dependency.

## Runtime layers
| Caller | Depends on | Relationship / risk |
|---|---|---|
| `app.py` | config, DB, auth, shared UI and portal renderers | Startup and role dispatch; high impact, all roles depend on it. |
| `hms.ui.common` | auth/accounts, models, config, Streamlit state | Login, invite/reset and session validity; high impact. |
| `hms.ui.admin` | models and access/directory/operations/diagnostics/clinical/nursing/accounts | Admin workflows; contains some direct ORM queries. |
| `hms.ui.patient` | appointments, operations, reports, health, access, notifications | Booking, upload, diagnostics and patient records. |
| `hms.ui.doctor` | clinical, access, directory, operations, diagnostics, AI, scribe, health | Care, authorized record reads, explicit AI. |
| `hms.ui.nurse` | nursing, health, medication, handovers, notifications | Assigned work, observations, medication event log. |
| `hms.services.*` | ORM models, audit/errors, peer services and helpers | Validation, authorization and persistence; verify invariants on edits. |
| `hms.db` | models, config, audit | Engine, schema creation, seeds and additive updates; very high compatibility risk. |
| `diagnostic_ai` + `hms.ml` | registry, diagnostics, authorized files/results, model artifacts | Optional inference path; artifact and preprocessing must match. |

There is no repository package mediating all database access. The ORM is used by service modules and, in selected views, directly by the UI.

## Workflow chains
- **Login:** `app.main` → `ui.common.current_user` / `login_register_view` → `services.auth.authenticate` → `security.verify_password` → User/account status + audit → Streamlit session state → role renderer.
- **Patient registration:** `login_register_view` → `auth.register_patient` → normalize/validate email and password → Argon2 hash → User + Patient profile/code → audit → app commit.
- **Appointments:** Patient `_appointments` → `directory.schedule_windows_for_date` for offered times → `appointments.book_appointment` repeats validation → Appointment + audit/notification → commit and refreshed patient view. Rules include the next-seven-day window, published hours, leave and conflicts.
- **Diagnostic setup/booking:** Admin `_diagnostics` → `operations.create_diagnostic_service` / slot creation; Doctor referral → `issue_diagnostic_referral`; Patient `_diagnostic_tests` → `book_diagnostic` → booking and slot reservation.
- **Result entry:** Admin `_diagnostics` → `diagnostics.save_result` → structured/text validation or `files.store_file` for image → DiagnosticResult and version → verification/release workflow. This is manually managed in HMS; no external LIS integration.
- **Doctor record access:** Doctor UI → `access` relationship and grant checks; diagnostic results additionally go through `doctor_accessible_results`, sensitivity and status checks → access audit where applicable.
- **AI:** Doctor `_ai_diagnostic_assistant` → `diagnostic_ai.run_analysis` → permission/result/model rechecks → `read_result_image` or diabetes feature schema → `ml.inference.predict` → AIAnalysis/AIPrediction + audit → `save_doctor_review`.

## High-impact modules
| File | Why dependencies are broad | Safer change pattern |
|---|---|---|
| `hms/models.py` | Shared ORM shapes and relationships | Update migrations, forms, services, demo data, renderers and tests together. |
| `hms/db.py` | Existing DB compatibility | Make schema updates idempotent; test on a copy of old DB and preserve backup. |
| `hms/services/access.py` | Patient data visibility and emergency grants | Add role, relationship, grant expiry/revocation and sensitivity tests. |
| appointments + directory services | Slot display and authoritative validation | Update both patient display and service checks, including leave/exceptions/capacity. |
| `hms/services/diagnostics.py` | Results, versions, access and release | Review Admin entry, Patient/Doctor views, AI inputs and migrations. |
| `diagnostic_ai.py` + `ml/inference.py` | Model input/output and stored predictions | Version preprocessing/schema; verify labels, artifact format and access checks. |

## Change impact examples
| Change | Primary files | Also inspect | Possible side effect |
|---|---|---|---|
| Add patient property | `models.py`, `db.py` | registration, patient views/services, demo-data, tests | Old DB lacks the column; UI and stored schema diverge. |
| Change appointment status | models + appointments service | all portal displays, alerts, capacity/room constraints | A closed visit may still occupy a slot or remain actionable. |
| Change who sees results | access + diagnostics services | Patient/Doctor views, AI flow, audit | Unauthorized disclosure or a valid result disappearing. |
| Add lab measurement | models + diagnostics service | Admin entry, result versions, Patient/Doctor rendering, model schema | Unit mismatch, history loss or AI feature drift. |
| Change model preprocessing | `ml/inference.py` / versioned adapter | research notebook, artifact, registry, diagnostic AI | Shape/scale/category mismatch can invalidate outputs. |
| Change schedule UI | admin UI + directory service | patient slot display and appointment submit service | Offered times may be unbookable or violate availability rules. |
| Change auth/session logic | common UI, auth, security | all four portal entry paths and session tests | Sign-in failure or stale access. |

## Database-change checklist
Persistent schema changes require reviewing `models.py`, `db.py` initialization and additive update logic. `create_all()` can create missing tables but does not generally add columns to an existing table; `_migrate_additive_columns()` covers selected SQLite columns. This is not an Alembic migration history. Test using a copy of the existing database and keep a backup for restoration.

## Cross-portal checklist
1. Search every reader and writer of the affected model/service.
2. Enforce permission at service boundaries, not only by hiding a control.
3. Keep status transitions consistent across Admin, Doctor, Nurse and Patient views.
4. Preserve existing audit and notification behavior where the workflow uses it.
5. Update focused tests and user documentation after code behavior is confirmed.

## Lower-risk versus coupled edits
Explanatory wording in a view is usually lower risk, but inspect the same function for workflow rules. Model shape, auth, access, appointment availability, diagnostics and model-input changes are coupled and can affect existing records or multiple portals. No persistent-data change should be treated as UI-only.
