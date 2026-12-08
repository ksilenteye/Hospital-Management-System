# Graph Report - HMS-Mark3  (2026-12-09)

## Corpus Check
- 87 files · ~82,727 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 23 file(s) not represented in the graph (top: .ipynb 8, .joblib 6, .csv 3)
- WARNING: 23 of 112 files seen (21%) have no supported extractor and are missing from this graph entirely. It may look complete while representing only part of the codebase.

## Summary
- 1006 nodes · 4892 edges · 38 communities (31 shown, 7 thin omitted)
- Extraction: 94% EXTRACTED · 6% INFERRED · 0% AMBIGUOUS · INFERRED: 302 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `f13a7c36`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- streamlit
- ValidationError
- diagnostics.py
- models.py
- doctor.py
- test_reports.py
- test_access_migration.py
- clinical.py
- require_approved_doctor
- AGENTS.md
- HMS-Mark3 Phase 2 Audit Corrections
- auth.py
- Chronological Operational Workflows
- compare_lung_models.py
- Chapter 4: Admin portal
- Chapter 5: Doctor portal
- Architecture and Workflow Diagrams
- HMS_mark2: Current System Overview
- Evidence Index
- Chapter 6: Nurse portal
- HMS_mark2: User Operation Guide
- FEATURE_MAP.md
- Portal Feature Distribution and Role Boundaries
- HMS_USER_OPERATION_GUIDE.md
- Chapter 7: Patient portal
- Database Entities, Relationships, and Ownership
- User
- Chapter 2: Starting the application
- HMS Mark2 clinical ML research plan
- Portal Connections and Data Movement
- Current Functional Coverage by HIS Category
- HMS_mark2 implementation plan and status
- DEMO_DATA.md
- screenshots/README.md
- HMS-Mark3 Phase 1 migration report
- HMS Codebase Knowledge Graph

## God Nodes (most connected - your core abstractions)
1. `User` - 224 edges
2. `ValidationError` - 186 edges
3. `PermissionDenied` - 128 edges
4. `log_audit()` - 101 edges
5. `Base` - 86 edges
6. `require_approved_doctor()` - 67 edges
7. `require_admin()` - 66 edges
8. `require_patient()` - 49 edges
9. `Role` - 42 edges
10. `record_observation()` - 41 edges

## Surprising Connections (you probably didn't know these)
- `Shared foundation` --references--> `User`  [INFERRED]
  HMS_CODEBASE_FILE_INDEX.md → hms/models.py
- `Shared foundation` --references--> `Nurse`  [INFERRED]
  HMS_CODEBASE_FILE_INDEX.md → hms/models.py
- `Shared foundation` --references--> `Patient`  [INFERRED]
  HMS_CODEBASE_FILE_INDEX.md → hms/models.py
- `Shared foundation` --references--> `ValidationError`  [INFERRED]
  HMS_CODEBASE_FILE_INDEX.md → hms/errors.py
- `Integrated model inventory` --references--> `AIModelRegistry`  [INFERRED]
  docs/DIAGNOSTIC_AI_INTEGRATION.md → hms/models.py

## Import Cycles
- None detected.

## Communities (38 total, 7 thin omitted)

### Community 0 - "streamlit"
Cohesion: 0.07
Nodes (49): main(), _runtime(), Workflow chains, Portals and common UI, Checkpoint questions, HMS Codebase Learning Roadmap, Practice loop, Recommended study sessions (+41 more)

### Community 1 - "ValidationError"
Cohesion: 0.07
Nodes (115): log_access(), PermissionDenied, ClinicalAcknowledgement, ClinicalEntry, ClinicalEntryAccessGrant, CorrectionStatus, CriticalEscalationEvent, EmergencyAccessGrant (+107 more)

### Community 2 - "diagnostics.py"
Cohesion: 0.08
Nodes (47): Data handling and safeguards, Diagnostic and AI integration, Image input checks, Integrated model inventory, Model configuration and dependencies, Scope and status, Verification, artifact_path() (+39 more)

### Community 3 - "models.py"
Cohesion: 0.07
Nodes (79): query_admin_access_history(), query_admin_audit_logs(), query_patient_access_history(), AccessDirection, AccessHistory, AccessRequest, AcknowledgementType, Admission (+71 more)

### Community 4 - "doctor.py"
Cohesion: 0.08
Nodes (58): DoctorAttendance, DoctorAvailability, book_appointment(), change_leave_affected_appointment(), leave_rebooking_options(), list_appointments(), update_appointment(), add_department() (+50 more)

### Community 5 - "test_reports.py"
Cohesion: 0.10
Nodes (42): extract_document(), extract_pdf_text(), ExtractionResult, _ocr_image(), ocr_pdf_pages(), parse_findings(), ParsedFinding, tesseract_available() (+34 more)

### Community 6 - "test_access_migration.py"
Cohesion: 0.06
Nodes (33): Change impact examples, Cross-portal checklist, Database-change checklist, High-impact modules, HMS Codebase Dependency Map, Lower-risk versus coupled edits, Runtime layers, HMS Codebase File Index (+25 more)

### Community 7 - "clinical.py"
Cohesion: 0.13
Nodes (47): Appointment, ClinicalReport, ClinicalReportVersion, MedicationCatalogueItem, Prescription, PrescriptionVersion, RestrictedRecordAccess, active_medications() (+39 more)

### Community 8 - "require_approved_doctor"
Cohesion: 0.32
Nodes (15): ClinicalScribeSession, ScribeAuditEvent, ScribeConsent, require_approved_doctor(), approve_mock_items(), audit_audio_action(), _event(), _extract_labeled_fields() (+7 more)

### Community 10 - "HMS-Mark3 Phase 2 Audit Corrections"
Cohesion: 0.29
Nodes (6): Diagnostic visibility acceptance policy, Finding-by-finding status, HMS-Mark3 Phase 2 Audit Corrections, Main files changed, Remaining limitations, Verification

### Community 11 - "auth.py"
Cohesion: 0.10
Nodes (45): main(), Shared foundation, unique_code(), make_session_factory(), HMSError, NotFound, AccountStatus, ApprovalStatus (+37 more)

### Community 12 - "Chronological Operational Workflows"
Cohesion: 0.12
Nodes (16): Admission and discharge, Appointment booking and consultation, Billing and follow-up, Chronological Operational Workflows, Clinical report and prescription, Diagnostics, Doctor registration, invitation and approval, Emergency access governance (+8 more)

### Community 13 - "compare_lung_models.py"
Cohesion: 0.06
Nodes (20): inspect_image(), get_task_spec(), TaskSpec, validate_sample(), evaluate_tabular_candidate(), model_status(), _sklearn(), audit_and_quarantine() (+12 more)

### Community 14 - "Chapter 4: Admin portal"
Cohesion: 0.17
Nodes (12): 4.1 Sign in and overview, 4.2 Set up facilities, 4.3 Review doctor registrations, 4.4 Create and manage nurse accounts, 4.5 Assign nurses to patients and create tasks, 4.6 Add specializations, 4.7 Handle emergency access requests, 4.8 Audit and access history (+4 more)

### Community 15 - "Chapter 5: Doctor portal"
Cohesion: 0.17
Nodes (12): 5.10 Calendar, diagnostics, and inpatient care, 5.11 Clinical scribe (text-only mock), 5.1 Sign in and approval, 5.2 Profile and workplaces, 5.3 Schedule and attendance, 5.4 Patient relationships and authorized records, 5.5 Appointments and consultation state, 5.6 Author a clinical report (+4 more)

### Community 16 - "Architecture and Workflow Diagrams"
Cohesion: 0.18
Nodes (10): Appointment booking, Architecture and Workflow Diagrams, Consultation and prescription, Diagnostic AI request and access flow, Interpretation, Nurse tasks and vitals, Overall architecture, Patient registration (+2 more)

### Community 17 - "HMS_mark2: Current System Overview"
Cohesion: 0.22
Nodes (8): Architecture and data storage, End-to-end paths and limitations, Evidence, HMS_mark2: Current System Overview, How information becomes visible, Roles and portals, Scope, System at a glance

### Community 18 - "Evidence Index"
Cohesion: 0.22
Nodes (8): Absent components from this checkout, Entry point, config and database, Evidence Index, Notifications, scribe and ML, Reports, privacy and access, Scheduling and clinical operations, Secondary documentation and tests, UI and authentication

### Community 19 - "Chapter 6: Nurse portal"
Cohesion: 0.25
Nodes (8): 6.1 Sign in and dashboard, 6.2 Work a nursing task, 6.3 Manage the appointment queue, 6.4 Record an observation, 6.5 Record a medication administration event, 6.6 Prepare or acknowledge a handover, 6.7 Review notifications, Chapter 6: Nurse portal

### Community 20 - "HMS_mark2: User Operation Guide"
Cohesion: 0.25
Nodes (8): Chapter 10: Current limits and planned work, Chapter 1: Introduction, Chapter 3: Login and authentication, Chapter 8: End-to-end demonstration, Chapter 9: Troubleshooting, Contents, HMS_mark2: User Operation Guide, Screenshots

### Community 21 - "FEATURE_MAP.md"
Cohesion: 0.25
Nodes (5): HMS_mark2 feature map, Explicitly deferred by user, Implementation checklist, Implemented in HMS_mark2, Simulated or dependent

### Community 22 - "Portal Feature Distribution and Role Boundaries"
Cohesion: 0.25
Nodes (7): Administrator portal, Authentication surface, Doctor portal, Nurse portal, Overlaps and inconsistencies, Patient portal, Portal Feature Distribution and Role Boundaries

### Community 24 - "HMS_USER_OPERATION_GUIDE.md"
Cohesion: 0.29
Nodes (4): HMS_mark2: Remaining gaps, Automated checks, HMS_mark2 testing summary, Scope limits

### Community 25 - "Chapter 7: Patient portal"
Cohesion: 0.29
Nodes (7): 7.1 Register and sign in, 7.2 View or update profile, 7.3 Book an appointment, 7.4 Maintain history and measurements, 7.5 Upload and review reports, 7.6 Doctor directory, sharing, transfers, and history, Chapter 7: Patient portal

### Community 26 - "Database Entities, Relationships, and Ownership"
Cohesion: 0.29
Nodes (6): Data access boundaries, Database conventions, Database Entities, Relationships, and Ownership, Entity groups and portal ownership, Main foreign-key relationships, Modeling caveats

### Community 27 - "User"
Cohesion: 0.11
Nodes (68): log_audit(), Services, _ensure_admin(), _ensure_demo_observation(), _ensure_doctor(), _ensure_nurse(), _ensure_patient(), _future_weekday() (+60 more)

### Community 28 - "Chapter 2: Starting the application"
Cohesion: 0.40
Nodes (5): Chapter 2: Starting the application, First-time setup, Prerequisites, Run and stop, Startup checks and common errors

### Community 29 - "HMS Mark2 clinical ML research plan"
Cohesion: 0.40
Nodes (5): Candidate models and mathematics, Dataset and target inventory, Feature definitions and preprocessing, HMS Mark2 clinical ML research plan, Reproducible implementation

### Community 30 - "Portal Connections and Data Movement"
Cohesion: 0.40
Nodes (4): Communication mechanism, Disconnected or incomplete paths, Portal Connections and Data Movement, Verified connections

### Community 38 - "HMS-Mark3 Phase 1 migration report"
Cohesion: 0.22
Nodes (8): Artifact contracts and verification, Artifact fingerprints, Code and workflow verification, Files merged or updated, HMS-Mark3 Phase 1 migration report, Important run-time and research limits, Phase 1 closeout, Scope and preserved architecture

### Community 39 - "HMS Codebase Knowledge Graph"
Cohesion: 0.22
Nodes (8): Architecture graph, Cross-portal graph, Database relationships (selected declared foreign keys), Execution flow, Feature-level dependency graph, HMS Codebase Knowledge Graph, Legend and accuracy notes, ML/AI integration

## Knowledge Gaps
- **7 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `streamlit`, `ValidationError`, `diagnostics.py`, `models.py`, `doctor.py`, `test_reports.py`, `clinical.py`, `require_approved_doctor`, `auth.py`?**
  _High betweenness centrality (0.095) - this node is a cross-community bridge._
- **Are the 36 inferred relationships involving `User` (e.g. with `query_admin_access_history()` and `query_admin_audit_logs()`) actually correct?**
  _`User` has 36 INFERRED edges - model-reasoned connections that need verification._
- **Should `streamlit` be split into smaller, more focused modules?**
  _Cohesion score 0.07023705004389816 - nodes in this community are weakly interconnected._
- **Why does `ValidationError` connect `User` to `ValidationError`, `diagnostics.py`, `models.py`, `doctor.py`, `test_reports.py`, `clinical.py`, `require_approved_doctor`, `auth.py`?**
  _High betweenness centrality (0.089) - this node is a cross-community bridge._
- **Are the 10 inferred relationships involving `ValidationError` (e.g. with `Shared foundation` and `test_duplicate_email_rejected()`) actually correct?**
  _`ValidationError` has 10 INFERRED edges - model-reasoned connections that need verification._
- **Should `ValidationError` be split into smaller, more focused modules?**
  _Cohesion score 0.07155635062611806 - nodes in this community are weakly interconnected._
- **Why does `PermissionDenied` connect `ValidationError` to `streamlit`, `diagnostics.py`, `models.py`, `doctor.py`, `test_reports.py`, `clinical.py`, `require_approved_doctor`, `auth.py`, `User`?**
  _High betweenness centrality (0.031) - this node is a cross-community bridge._