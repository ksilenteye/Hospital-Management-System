# Implementation checklist

## Implemented in HMS_mark2

- Shared login and role routing for admin, doctor, nurse, and patient accounts
- Patient registration and reviewed identity status; doctor invitations and approval; password change/reset simulations
- Management-owned weekly/date schedules, Admin-set minimum appointment capacity, doctor-selected capacity above the minimum, attendance, leave requests, patient-confirmed leave-related appointment changes, and ward-round calendar entries
- Nursing assignments, tasks, observations, medication administration event log, handovers, and notifications
- Encounter-linked clinical reports and prescriptions with draft/final versions and amendments
- Patient report uploads, OCR when Tesseract is installed, access grants, emergency access, and audit history
- Central facility setup for departments, rooms, wards, beds, and doctor assignments; Admin appointment calendar/room allocation and leave-request approvals
- Inpatient wards/beds, admission, bed transfer, discharge summary, and append-only admission history
- Diagnostic service catalogue, referral-gated booking, capacity-limited slots, check-in/in-progress/completed states, image upload and structured lab input, version-preserving corrections, doctor verification, patient result history and patient-managed result permissions
- Doctor-triggered AI Diagnostic Assistant, model registry, artifact/schema validation, access rechecks, analysis/prediction history, bounded explanation metadata, optional private Grad-CAM overlay, doctor assessment, and audit entries
- Patient privacy request/review queue, three sensitivity levels, and purpose- and time-limited record-specific grants
- Standalone doctor invitation acceptance page with invited email and post-acceptance Doctor Code; account remains pending Admin approval
- Emergency request scope selection by Admin, auto-generated Grant ID display, and dropdown-based in-system report-disclosure logging
- Clinical scribe consent, clinician-entered transcript mock, structured extraction, clinician review, and audit events
- Seven separate ML task specifications and optional research pipelines; model inference adapters are present but there are no supplied trained artifacts and no clinical model is currently active

## Explicitly deferred by user

- General appointment rescheduling outside approved-leave cases
- External hospital exchange

## Simulated or dependent

- OCR for scanned material depends on local Tesseract.
- Scribe is a text-only mock: there is no microphone capture, audio storage/playback, speech recognition, or AI extraction service.
- ML training workflows are research scaffolds; the Doctor Portal has artifact-backed, permission-checked inference adapters, but no supplied model weights are available. Dataset access, training/export, artifact verification and clinical validation remain future work.
- Doctor invitation and password-reset delivery are not connected to email; one-time tokens are shown only when `HMS_LOCAL_TOKEN_DISPLAY=true`.
- Diagnostic technical results are entered as text by Admin and require an authorized doctor to verify and release; no lab instrument or external diagnostic system is connected.
- Image and structured results can be uploaded/entered by Admin after lab check-in; the original result is versioned when corrected. The doctor must have an active care relationship plus an unexpired, patient-granted result permission.
- AI analysis never starts on upload. It is manually triggered by a doctor and records the source result version, model version, prediction, explanation metadata and doctor review separately. No output is stored as a diagnosis.
- The supplied Models_CodeFile has no model artifact. The Brain Tumor notebook is missing. MobileNet and diabetes notebooks do not export their trained model. DenseNet201 remains inactive because its notebook evaluated one test batch with augmented test input and did not expose class labels.
- Medication schedules are not generated and medicines are never automatically marked administered.
- Use synthetic data only. This prototype is not a production clinical system.

The SQLite schema version is 15. Existing databases are upgraded additively at startup. Back up `data/hms.db` before updating; restore the backup to roll back.
