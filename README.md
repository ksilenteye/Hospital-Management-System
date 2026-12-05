# Revised Hospital Management System

This is an academic single hospital prototype. It is not a production clinical system or an emergency care service. Use synthetic data only.

## Setup

Use Python 3.11 or newer. From this folder, create a virtual environment and install dependencies:

```powershell
cd C:\Users\Hp\Desktop\hospital-management-system\HMS_mark2
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Create the first administrator with a strong password:

```powershell
python -m hms.bootstrap --email admin@example.com --password "choose-a-long-password"
```

Start the shared application:

```powershell
streamlit run app.py
```

The app stores its default database and uploads under `HMS_mark2\data`. Set `HMS_DATABASE_URL` or `HMS_UPLOAD_DIR` in the environment to change those locations.

On the first app start after updating an existing database, `init_db()` creates new tables and applies additive SQLite column updates. Back up `data/hms.db` before upgrading. The app does not currently provide a general rollback or cross-database migration command; restore the backup to roll back.

### Local invitation and password-reset simulation

Email delivery is not configured. For a private local demonstration only, set `HMS_LOCAL_TOKEN_DISPLAY=true` in `.env`. Admin → **Doctors** will then display a one-time invitation token, and **Password reset** can display a one-time reset token. Tokens are stored hashed, expire (72 hours for invitations, 30 minutes for reset), and are single use. Do not enable token display on a shared or production system. Configure a secure email sender before exposing these flows to users outside the local machine. Doctor invitees set a password, then remain pending until an Admin approves the account.

## Portals

The shared sign in routes users to the admin, doctor, nurse, or patient portal. Patients can register. Doctors can register and wait for admin review. Admins create nurse accounts from Accounts and assign nurses to patients there. Doctors and admins can create categorized, typed nursing tasks with optional due times. Nurses have a finalized-order medication event log, shift handover, and in-app notification center. Medication schedules are not generated and the app never marks a medicine administered automatically. There is no public nurse registration.

Each signed-in portal shows a live local date/time clock in the sidebar. It refreshes every second and uses the desktop/server timezone, matching the appointment forms' local clock.

## Existing work reused

The revised app reuses selected authentication, patient and doctor UI, report upload and extraction, observation versioning, patient controlled record grants, emergency access, facility availability, and audit modules. The source application remains at the project root.

## Current scope

See `FEATURE_MAP.md`, `IMPLEMENTATION_CHECKLIST.md`, `docs/HMS_USER_OPERATION_GUIDE.md`, `docs/DIAGNOSTIC_AI_INTEGRATION.md`, and `docs/DEMO_DATA.md`. Use `python -m hms.demo_data` to populate the configured local database with fictional portal data. Facilities centrally configure departments, consultation rooms, wards, beds, and doctor assignments. Management publishes doctor hours, reviews leave requests, sets minimum capacity and schedules ward rounds; doctors record attendance and choose capacity above the minimum. Admins assign nurses to doctor-specific appointment queues. Appointment views group visits newest day first. SQLite-backed portal changes refresh across signed-in sessions within about two seconds. Starting a doctor consultation opens its report, prescription, and consent-gated text-only mock scribe workspace; scribe suggestions remain clinician-reviewed and editable. Approved leave triggers patient alerts and patient-confirmed alternatives for overlapping appointments. General appointment rescheduling outside approved-leave changes and external hospital exchange remain deferred. The Doctor Portal has an explicitly triggered, permission-checked AI Diagnostic Assistant with versioned review records, but no supplied model artifacts are available, so it cannot currently produce predictions. OCR depends on local Tesseract. Use synthetic data only; this prototype is not production clinical software.

## Local code graph for development

HMS_mark2 includes a locally generated Graphify code graph for code navigation. The graph files live in `graphify-out/`; `.graphifyignore` keeps environment secrets, local databases, uploads, generated runtime files, and model notebooks out of the graph. On this Windows workspace, use the CLI installed in the parent development environment:

```powershell
..\.venv\Scripts\graphify.exe query "How does patient appointment booking work?"
..\.venv\Scripts\graphify.exe path "book_appointment" "schedule_windows_for_date"
..\.venv\Scripts\graphify.exe update .
```

The CLI is a development tool, not an HMS runtime dependency. Graph generation and AST updates run locally without an LLM call.

### Diagnostic AI artifacts

The supplied Models_CodeFile directory contains notebooks, not trained model files. To configure verified artifacts, place them under models/ or set HMS_MODEL_DIR in .env and install only the relevant optional packages from requirements-ml.txt. An Admin must validate and activate a model in Admin → Diagnostics. The artifact input shape, class count, and diabetes feature schema are checked before activation. Brain Tumor Detection stays unavailable until its missing notebook, actual class labels, and artifact are supplied. DenseNet201 is deliberately blocked pending corrected full-test evaluation and verified class labels. Do not treat notebook-reported metrics as clinical validation.

Doctor schedules support recurring weekdays, date-specific monthly overrides, and 1–6 appointments per hour as evenly spaced slots. Doctors check in/out separately; existing appointments are not automatically transferred when a date becomes unavailable. Doctor invitations open a standalone password setup view and show the generated Doctor Code after acceptance. Diagnostic access uses patient-granted scopes; AI analysis is manual and no output becomes a diagnosis.

Run the copied automated tests with:

```powershell
pytest
```
