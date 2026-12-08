# HMS Codebase Knowledge Graph

Scope: HMS-Mark3 source. Arrows below reflect imports, calls, data handoff, or declared foreign keys, and labels state which. These are focused maps, not a complete AST graph.

## Architecture graph
```mermaid
flowchart TD
  app[app.py] -->|loads| config[hms/config.py]
  app -->|initializes| db[hms/db.py]
  app -->|session and auth UI| common[hms/ui/common.py]
  common -->|role dispatch in app.py| portals[Admin / Doctor / Nurse / Patient UI]
  portals -->|workflow calls| services[hms/services/*]
  services -->|ORM queries| models[hms/models.py]
  services -->|utilities| util[Audit / Files / Extraction / Notifications / Security]
  doctor[Doctor UI] -->|explicit assistant action| ai[hms/services/diagnostic_ai.py]
  ai -->|prediction adapter| infer[hms/ml/inference.py]
  infer -->|registry metadata| models
  db -->|metadata + additive updates| models
```
`hms/services` is the business-rule layer; there is no repository package. Some admin UI functions make direct ORM queries.

## Execution flow
```mermaid
flowchart LR
  A[app.py main] --> B[_runtime settings and DB]
  B --> C[current_user session lookup]
  C -->|missing user| D[login_register_view]
  C -->|authenticated| E[role portal render]
  E --> F[user action -> service validation]
  F --> G[SQLAlchemy session -> SQLite]
  G --> H[app.py finally commits and closes]
  H --> I[Streamlit rerun / refreshed view]
  I -. SQLite PRAGMA data_version poll every 2s .-> E
```

## Cross-portal graph
```mermaid
flowchart LR
  Admin -->|schedules, facilities, staffing| SharedDB[(SQLite)]
  Doctor -->|consultation, tasks, requests| SharedDB
  Nurse -->|assigned queue, observations, handover| SharedDB
  Patient -->|appointments, reports, consent| SharedDB
  SharedDB -->|authorized reads| Admin
  SharedDB -->|authorized reads| Doctor
  SharedDB -->|assigned work| Nurse
  SharedDB -->|own records| Patient
```
Shared storage does not imply unrestricted reads; role, relationship and record grants are checked.

## Feature-level dependency graph
```mermaid
flowchart TD
  patientUI[hms/ui/patient.py _appointments] --> book[hms/services/appointments.py book_appointment]
  book --> schedule[hms/services/directory.py schedule_windows_for_date]
  book --> appointment[(Appointment ORM)]
  patientUI2[hms/ui/patient.py _diagnostic_tests] --> diagbook[hms/services/operations.py book_diagnostic]
  diagbook --> slot[(DiagnosticSlot / Booking)]
  admin[hms/ui/admin.py _diagnostics] --> result[hms/services/diagnostics.py save_result]
  result --> version[(DiagnosticResultVersion)]
  doc[hms/ui/doctor.py _ai_diagnostic_assistant] --> run[hms/services/diagnostic_ai.py run_analysis]
  run --> access[hms/services/diagnostics.py result access checks]
  run --> infer[hms/ml/inference.py predict]
  infer --> pred[(AIAnalysis / AIPrediction)]
  doc --> review[save_doctor_review]
  review --> audit[(AuditEvent)]
```

## Database relationships (selected declared foreign keys)
```mermaid
erDiagram
  USER ||--o| PATIENT : profile
  USER ||--o| DOCTOR : profile
  USER ||--o| NURSE : profile
  PATIENT ||--o{ APPOINTMENT : books
  DOCTOR ||--o{ APPOINTMENT : attends
  FACILITY_ROOM ||--o{ APPOINTMENT : hosts
  HEALTHCARE_FACILITY ||--o{ DEPARTMENT : contains
  HEALTHCARE_FACILITY ||--o{ DOCTOR_WORKPLACE : assigns
  HEALTHCARE_FACILITY ||--o{ WARD : contains
  WARD ||--o{ BED : contains
  PATIENT ||--o{ ADMISSION : has
  BED ||--o{ ADMISSION : allocated
  PATIENT ||--o{ DIAGNOSTIC_BOOKING : books
  DIAGNOSTIC_BOOKING ||--o| DIAGNOSTIC_RESULT : produces
  DIAGNOSTIC_RESULT ||--o{ DIAGNOSTIC_RESULT_VERSION : versions
  DIAGNOSTIC_RESULT ||--o{ AI_ANALYSIS : input
  AI_ANALYSIS ||--o{ AI_PREDICTION : produces
  AI_ANALYSIS ||--o{ AI_DOCTOR_REVIEW : reviewed
  DOCTOR ||--o{ DOCTOR_NURSE_ASSIGNMENT : assigned
  NURSE ||--o{ DOCTOR_NURSE_ASSIGNMENT : linked
```
This is a subset of `hms/models.py`; many audit, privacy, version, lookup, grant and notification tables are omitted.

## ML/AI integration
```mermaid
flowchart LR
  R[Released diagnostic result] --> UI[Doctor explicitly selects model + result]
  UI --> S[diagnostic_ai.run_analysis: recheck grants and model]
  S -->|image| I[read_result_image: authorized file read]
  S -->|tabular| T[diabetes feature schema validation]
  I --> P[inference.predict]
  T --> P
  P --> X[explanation / optional heatmap]
  X --> D[AIAnalysis + AIPrediction + audit]
  D --> H[Doctor review saved separately]
  Gate{active verified artifact present?} -->|no| F[No live prediction; failure/status]
  S --> Gate
  Gate -->|yes| P
```

## Legend and accuracy notes
- Solid arrows mean a source-level call, data flow, or declared ORM FK, as labeled.
- Dashed arrows mean polling/refresh relationship.
- The ER diagram omits entities; omissions do not mean absent relationships.
- `hms/db.py` uses `create_all` and selected additive SQLite updates; schema version is 16, not a full migration framework.
- Auth uses Streamlit session state (`user_id`, `auth_version`) checked against `User.session_version`; passwords use Argon2.
- Cross-portal refresh polls SQLite `PRAGMA data_version` every two seconds; this is not push delivery.
- `graphify-out` is inherited from Mark2 and titled as such; diagrams were checked against Mark3 source instead of treated as authoritative.
- No trained model artifacts were found in the copied project; runtime prediction is artifact-gated.
