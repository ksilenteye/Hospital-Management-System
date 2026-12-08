# HMS-Mark3 Phase 2 Audit Corrections

**Status:** Implementation and targeted regression verification completed; see the test report below for scope and limits.

This report follows the agreed Phase 2 order and the clarified diagnostic visibility policy. It is separate from the Phase 1 migration record in `docs/ML_MODEL_MIGRATION_REPORT.md`.

## Diagnostic visibility acceptance policy

- Patients can view their own raw diagnostic report as soon as it is submitted, including results awaiting verification or doctor interpretation.
- AI predictions, class scores, heatmaps, model details and other inference output remain doctor-only reference information.
- Patients see an AI-linked clinical assessment only after the doctor records it with the `Reviewed` status and supplies a clinical assessment.
- AI never publishes or approves a diagnosis by itself.
- The patient upload, doctor referral and administrator demonstration paths continue to use the existing diagnostic services.

Service and portal queries enforce the distinction. The regression suite includes checks for immediate raw-result access and for patient-visible assessments excluding prediction output.

## Finding-by-finding status

| Finding | Status | Correction |
|---|---|---|
| F01 Local password-reset token exposure | Implemented | Local token display is effective only in development/test environments; the example configuration now declares the environment. |
| F02 Diagnostic visibility and release | Implemented | Raw results remain patient-visible before release; patient assessment listing returns only completed analyses with a doctor review marked `Reviewed`, exposing the doctor's assessment rather than AI prediction fields. |
| F03 Consent revocation | Implemented | Scoped privacy/relationship revocation includes diagnostic result grants; revocation is audited and does not reactivate an old grant. |
| F04 Transaction handling and partial writes | Implemented | Clinical report, prescription, diagnostic booking and related multi-write operations use nested transactions; Streamlit reruns commit completed user actions while render failures roll back. |
| F05 Nurse task assignment/state | Implemented | Existing nurse/patient assignment checks and task-state transitions are preserved; completed tasks cannot be reopened. |
| F06 Management-owned schedules | Implemented | Legacy schedule mutation functions require administrator authorization; doctors retain attendance and leave request workflows. |
| F07 Ward-round/appointment conflict | Implemented | Appointment booking and leave replacement candidates reject overlapping ward-round visits. |
| F08 Leave replacement/cancellation | Implemented | Replacement candidates still support another doctor at the same time or the same doctor at another time; cancellation clears reschedule markers and cannot be rebooked through that flow. |
| F09 Doctor-specific admissions | Implemented | Doctor admission queries require the doctor to be the treating doctor for that patient admission. |
| F10 Proxy authorization | Partially implemented | Registration, listing and revocation are owner/admin scoped; proxy users must be active patient accounts, authorization references are required, expiry is validated, and dependent lookup filters expired grants. A complete patient-facing proxy-management workflow is not present in this build. |
| F11 Amended observation validation/alerts | Implemented | Corrections validate and canonicalize values, recalculate critical status, create alerts when a correction becomes critical, and close pending alerts when an approved correction removes critical status. |
| F12 Prescription replacement | Implemented | Finalized prescriptions superseded by finalized amendments are excluded from effective-order lists while history remains stored. |
| F13 Schema upgrade/version integrity | Implemented | Additive schema migration failures now surface with table/column context; schema versions newer than the application are rejected, and version state advances only after migration work succeeds. |
| F14 Diagnostic booking validation | Implemented | Booking validates active service/slot, referral requirements, duplicate bookings and capacity; reservation increment and booking insertion are atomic. |
| F15 Diagnostic model routing/image validation | Implemented | Available models are filtered by category, modality, preprocessing metadata and labels; brain and lung images are screened by the corresponding validators before inference. Missing/incompatible models are not substituted silently. |
| F16 Multi-workplace schedule consistency | Implemented | Management schedule creation/replacement, restoration and date overrides reject conflicting active hours at another active workplace; booking also rejects ambiguous overlapping windows. |
| F17 Optional tabular model trainer defect | Deferred | This was marked optional and was outside the agreed Phase 2 correction order; no trainer behavior was changed. |
| F18 Restricted grant purpose | Implemented | Restricted clinical reads require an allowed purpose (`treatment` or `follow_up`); emergency access remains a separate audited flow. |
| F19 Active-account enforcement | Implemented | Role-protected operations deny non-active accounts; pending doctors can still authenticate to see their pending-status page. |
| F20 Emergency sign-off/expiry | Implemented | Emergency grant duration is bounded to 1–24 hours; disclosure and post-access review require an active authorized reviewer and a nonblank review note. |
| F21 Latest scribe consent | Implemented | The most recent consent decision is selected first and then checked for consent and revocation, preventing an older positive decision from overriding a newer denial. |
| F22 Relationship request UI state | Implemented | Doctor/patient relationship views include the current user's outgoing pending requests. |
| F23 Emergency-only doctor navigation | Implemented | Doctor navigation can reach patient/report context covered by an active, unexpired emergency grant, with the service continuing to enforce grant scope. |
| F24 No-show workflow | Implemented | Nurses cannot mark no-show until 15 minutes after the appointment start. |
| F26 Consultation dialog transaction | Implemented | Clinical and prescription writes are atomic savepoint operations; the app-level rerun handling commits completed actions and rolls back render exceptions. |
| F27 Duplicate diagnostic result writers | Implemented | Operations-layer result submission delegates to the canonical diagnostic result writer. |
| F29 Outdated nurse booking fixture | Implemented | The positive queue fixture now assigns the nurse to the doctor before arrival; a separate negative test still verifies an unassigned nurse is denied. |
| F31 Model version preservation | Implemented | Analysis input snapshots include model key/version, architecture, preprocessing and class labels; history displays the saved version rather than mutable current registry data. |
| F32 End-of-day schedule formatting | Implemented | A 1440-minute end time renders as `24:00` instead of wrapping to `00:00`. |
| F33 Cancelled schedule visibility | Implemented | Doctor and administrator schedule views display cancelled schedule history. |

## Main files changed

- `hms/config.py`, `.env.example`, `hms/db.py`, `app.py`
- `hms/services/access.py`, `appointments.py`, `auth.py`, `clinical.py`, `diagnostic_ai.py`, `diagnostics.py`, `directory.py`, `health.py`, `nursing.py`, `operations.py`, `scribe.py`, `sensitivity.py`
- `hms/ui/admin.py`, `hms/ui/doctor.py`, `hms/ui/patient.py`
- Regression tests in `tests/test_access.py`, `test_accounts.py`, `test_appointments.py`, `test_emergency_transfers.py`, `test_facilities_availability.py`, `test_nursing.py`, and `test_remaining_workflows.py`
- `graphify-out/` refreshed with the updated local source graph.

## Verification

- Focused five-test regression set: **5 passed**, covering appointment queue booking, workplace schedule isolation/overlap rejection, diagnostic slot capacity, and consent revocation.
- Diagnostic capacity regression after updating its second-patient fixture: **1 passed**.
- Broader audit-related test selection: **56 collected, 0 failures**. The preceding run exposed a test-fixture issue, corrected by establishing the required doctor–patient relationship for the second patient.
- Read-only AST syntax parse: **57 Python files passed**.
- Graphify update: succeeded; 1,006 nodes and 4,892 edges. Non-code ML files are intentionally outside the code graph's supported extractors.
- GitHub packaging: deployable source, documentation, tests, and compact inference artifacts are included; the 471 MB EfficientNet checkpoint and 515 MB training archive are excluded by `.gitignore` because GitHub rejects files above 100 MB. Their local paths and hashes remain recorded in the migration report.
- `compileall` could not write bytecode in this checkout because `.pyc` output is blocked by filesystem permissions. The AST parse does not write files.
- No manual four-portal browser acceptance run was performed in this verification pass. No model inference was repeated; model loading/inference evidence remains in the Phase 1 migration report.

## Remaining limitations

- F10 has backend authorization safeguards but no complete patient-facing workflow for registering and revoking proxies.
- F17 remains deferred as an optional item, consistent with the agreed order.
- The automated regression selection does not replace a manual end-to-end portal walkthrough.
- Manual Streamlit/browser validation and real model inference were not part of this Phase 2 verification run.
