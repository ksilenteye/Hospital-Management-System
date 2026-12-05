# Architecture and Workflow Diagrams

Solid paths are supported by current code. Dashed paths denote mocked, manual, or disconnected edges.

## Overall architecture

~~~mermaid
flowchart TD
  Browser[User browser / Streamlit session] --> App[app.py Streamlit entry]
  App --> Common[common.py authentication UI]
  App --> Admin[Admin portal]
  App --> Doctor[Doctor portal]
  App --> Nurse[Nurse portal]
  App --> Patient[Patient portal]
  Admin --> Services[Shared hms.services Python functions]
  Doctor --> Services
  Nurse --> Services
  Patient --> Services
  Services --> ORM[SQLAlchemy models and session]
  ORM --> DB[(Configured database; SQLite default)]
  Services --> Files[Local report storage]
  Files --> DB
  Services --> Notify[Notifications and audit rows]
  Notify --> DB
  Notify -. mock log only .-> EmailSMS[Email / SMS]
  Reports[Local report extraction] -. optional OCR tools .-> Services
  Doctor -->|manual authorized request| AI[Diagnostic AI service]
  AI --> Registry[Model registry and verified local artifacts]
  AI --> Predictions[Versioned prediction and doctor review]
  AI --> Services
  AI -. no supplied trained weights .-> Registry
~~~

## Diagnostic AI request and access flow

~~~mermaid
sequenceDiagram
  actor D as Doctor
  participant UI as Doctor Portal
  participant S as diagnostic_ai service
  participant Access as Diagnostic permission checks
  participant ML as Inference adapter
  participant DB as Database
  participant F as Private upload storage
  D->>UI: Select result and confirm Run AI Analysis
  UI->>S: Request result id and model key
  S->>Access: Check doctor relation and patient grant
  S->>DB: Save running analysis with result version
  S->>Access: Recheck permission before inference
  S->>F: Read source image only after authorization
  S->>ML: Validate and run installed model artifact
  ML-->>S: Prediction and bounded explanation metadata
  S->>F: Store optional private Grad-CAM overlay
  S->>DB: Save prediction and completion audit
  D->>UI: Review output and record independent assessment
  UI->>S: Read history/overlay with current access check
~~~

## Portal interaction

~~~mermaid
flowchart LR
  Patient[Patient] -->|register, book, upload, grant| Shared[(Shared database)]
  Admin[Administrator] -->|approve, configure, assign, review| Shared
  Doctor[Doctor] -->|encounter, prescription, task, observation| Shared
  Nurse[Nurse] -->|queue, task status, vitals, handover| Shared
  Shared -->|authorized records and final docs| Doctor
  Shared -->|assigned patients and tasks| Nurse
  Shared -->|own data and released results| Patient
  Shared -->|operational views and audit| Admin
  Shared -. notifications show on refresh; email/SMS mocked .-> Patient
~~~

## Patient registration

~~~mermaid
sequenceDiagram
  actor P as Patient
  participant UI as common.py
  participant Auth as services.auth
  participant DB as Database
  participant A as Admin
  P->>UI: Submit identity and password
  UI->>Auth: register_patient
  Auth->>Auth: normalize, validate, hash, check uniqueness
  Auth->>DB: User + Patient(patient_code, pending identity)
  Auth->>DB: patient.register audit
  UI-->>P: Sign in and show code
  A-->>DB: Optional identity review
~~~

## Appointment booking

~~~mermaid
sequenceDiagram
  actor P as Patient
  participant UI as patient.py
  participant S as appointments.book_appointment
  participant D as directory.schedule_windows_for_date
  participant DB as Database
  participant N as notifications.send_notification
  P->>UI: Select doctor and slot
  UI->>S: doctor, time, type, reason
  S->>D: Validate active workplace schedule
  S->>DB: Check status, leave, conflicts
  S->>DB: Insert Appointment + audit
  S->>N: Notify doctor and assigned nurses
  N->>DB: Insert Notification rows
  DB-->>UI: Commit at request end
~~~

## Consultation and prescription

~~~mermaid
flowchart TD
  Admin[Admin publishes schedule] --> Book[Patient books Appointment]
  Book --> Queue[Nurse marks arrived then ready]
  Queue --> Alert[In-app doctor notification]
  Alert --> Encounter[Doctor marks in progress]
  Encounter --> Draft[Save report/prescription versions]
  Draft --> Final[Doctor validates and finalizes]
  Final --> Patient[Patient sees finalized documents]
  Encounter -. mock transcript .-> Scribe[ClinicalScribeSession]
  Scribe -. manual re-entry .-> Draft
~~~

~~~mermaid
flowchart LR
  Catalogue[Admin medication catalogue] --> Doctor[Doctor drafts prescription]
  Doctor --> Version[Prescription + version]
  Version --> Finalized[Finalized]
  Finalized --> Patient[Patient reads]
  Finalized --> Nurse[Nurse sees assigned patient order]
  Nurse --> MAR[MedicationAdministration record]
  Finalized -. no stock decrement/dispensing .-> Pharmacy[No pharmacy workflow]
~~~

## Nurse tasks and vitals

~~~mermaid
flowchart TD
  Admin[Admin assigns patient / task type] --> Task
  Doctor[Doctor creates task] --> Task[NursingTask]
  Task --> Nurse[Nurse updates status/outcome]
  Nurse --> Obs[PatientObservation + version]
  Obs --> Review[Doctor reviews]
  Obs -->|critical rule| Escalation[CriticalEscalationEvent]
  Escalation --> Notice[Notification / alert banner]
  Notice --> Ack[Digital or verbal acknowledgment]
~~~

## Report upload and emergency access

~~~mermaid
sequenceDiagram
  actor P as Patient
  participant R as services.reports
  participant FS as Local upload directory
  participant DB as Database
  actor D as Authorized doctor
  P->>R: Upload file, type and sensitivity
  R->>FS: Validate and store randomized filename
  R->>DB: MedicalReport metadata
  R->>R: Extract text / optional OCR
  R->>DB: Extraction, findings, duplicate candidates
  P->>DB: Explicit access grant
  D->>R: Read after permission check
  D->>DB: Review candidates
  Note over D,DB: Candidate is not automatically PatientObservation
~~~

~~~mermaid
sequenceDiagram
  actor D as Doctor
  actor A as Administrator
  participant S as services.access
  participant DB as Database
  D->>S: Request patient and scope with reason
  S->>DB: Pending request + audit
  A->>S: Approve/reject with scope and duration
  alt Approved
    S->>DB: Grant with generated ID and expiry
    D->>S: Disclose permitted record
    S->>DB: Disclosure + audit
    D->>S: Submit post-access review
    A->>S: Review request
  else Admin unavailable
    S-->>D: No app self-approval; local procedure is outside app
  end
~~~

## Interpretation

The portals execute in one process and use shared storage. Diagrams do not represent deployment isolation or real-time messaging.
