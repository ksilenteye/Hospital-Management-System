# Graph Report - HMS_mark2  (2026-12-05)

## Corpus Check
- 79 files · ~73,772 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 2 file(s) not represented in the graph (top: (none) 1, .ini 1)

## Summary
- 913 nodes · 5223 edges · 34 communities (27 shown, 7 thin omitted)
- Extraction: 79% EXTRACTED · 21% INFERRED · 0% AMBIGUOUS · INFERRED: 1111 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- admin.py
- ValidationError
- diagnostics.py
- User
- require_approved_doctor
- test_reports.py
- Role
- clinical.py
- scribe.py
- AGENTS.md
- Chronological Operational Workflows
- Chapter 4: Admin portal
- Chapter 5: Doctor portal
- Architecture and Workflow Diagrams
- HMS_mark2: Current System Overview
- Evidence Index
- Chapter 6: Nurse portal
- HMS_mark2: User Operation Guide
- FEATURE_MAP.md
- Portal Feature Distribution and Role Boundaries
- Revised Hospital Management System
- HMS_USER_OPERATION_GUIDE.md
- Chapter 7: Patient portal
- Database Entities, Relationships, and Ownership
- Diagnostic and AI integration
- Chapter 2: Starting the application
- HMS Mark2 clinical ML research plan
- Portal Connections and Data Movement
- Current Functional Coverage by HIS Category
- HMS_mark2 implementation plan and status
- DEMO_DATA.md
- screenshots/README.md

## God Nodes (most connected - your core abstractions)
1. `User` - 239 edges
2. `ValidationError` - 201 edges
3. `PermissionDenied` - 144 edges
4. `log_audit()` - 101 edges
5. `Base` - 86 edges
6. `Role` - 84 edges
7. `require_approved_doctor()` - 73 edges
8. `Doctor` - 70 edges
9. `Patient` - 69 edges
10. `require_admin()` - 59 edges

## Surprising Connections (you probably didn't know these)
- `Setup` --references--> `init_db()`  [INFERRED]
  README.md → hms/db.py
- `Scope and status` --references--> `DiagnosticBooking`  [INFERRED]
  docs/DIAGNOSTIC_AI_INTEGRATION.md → hms/models.py
- `Scope and status` --references--> `DiagnosticResult`  [INFERRED]
  docs/DIAGNOSTIC_AI_INTEGRATION.md → hms/models.py
- `test_doctor_pending_until_approved()` --uses--> `ApprovalStatus`  [INFERRED]
  tests/test_auth.py → hms/models.py
- `ctx()` --uses--> `FacilityType`  [INFERRED]
  tests/conftest.py → hms/models.py

## Import Cycles
- None detected.

## Communities (34 total, 7 thin omitted)

### Community 0 - "admin.py"
Cohesion: 0.09
Nodes (87): main(), HMSError, AccessDirection, AccessHistory, AccessRequest, Admission, AdmissionHistory, Appointment (+79 more)

### Community 1 - "ValidationError"
Cohesion: 0.07
Nodes (148): log_access(), PermissionDenied, ValidationError, AcknowledgementType, CanonicalReassignmentHistory, ClinicalAcknowledgement, ClinicalEntry, ClinicalEntryAccessGrant (+140 more)

### Community 2 - "diagnostics.py"
Cohesion: 0.08
Nodes (69): Scope and status, Settings, seed_demo_data(), artifact_path(), _diabetes_feature_contributions(), explain_prediction(), gradcam_overlay(), load_model() (+61 more)

### Community 3 - "User"
Cohesion: 0.11
Nodes (54): log_audit(), query_admin_access_history(), query_admin_audit_logs(), query_patient_access_history(), NotFound, DoctorNurseAssignment, MedicationAdministration, Notification (+46 more)

### Community 4 - "require_approved_doctor"
Cohesion: 0.13
Nodes (41): DoctorAttendance, DoctorAvailability, DoctorScheduleException, FacilityRequest, FacilityStatus, FacilityType, require_approved_doctor(), add_department() (+33 more)

### Community 5 - "test_reports.py"
Cohesion: 0.06
Nodes (31): extract_document(), extract_pdf_text(), ExtractionResult, _ocr_image(), ocr_pdf_pages(), parse_findings(), ParsedFinding, tesseract_available() (+23 more)

### Community 6 - "Role"
Cohesion: 0.05
Nodes (82): _runtime(), main(), unique_code(), _bool(), load_settings(), create_engine_from_settings(), _ensure_sqlite_parent(), init_db() (+74 more)

### Community 7 - "clinical.py"
Cohesion: 0.21
Nodes (31): ClinicalReport, ClinicalReportVersion, MedicationCatalogueItem, Prescription, PrescriptionVersion, active_medications(), add_medication_catalogue_item(), _content() (+23 more)

### Community 8 - "scribe.py"
Cohesion: 0.36
Nodes (14): ClinicalScribeSession, ScribeAuditEvent, ScribeConsent, approve_mock_items(), audit_audio_action(), _event(), _extract_labeled_fields(), record_consent() (+6 more)

### Community 12 - "Chronological Operational Workflows"
Cohesion: 0.12
Nodes (16): Admission and discharge, Appointment booking and consultation, Billing and follow-up, Chronological Operational Workflows, Clinical report and prescription, Diagnostics, Doctor registration, invitation and approval, Emergency access governance (+8 more)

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
Nodes (8): Chapter 10: Current limits and planned work, Chapter 1: Introduction, Chapter 3: Login and ,mauthentication, Chapter 8: End-to-end demonstration, Chapter 9: Troubleshooting, Contents, HMS_mark2: User Operation Guide, Screenshots

### Community 21 - "FEATURE_MAP.md"
Cohesion: 0.25
Nodes (5): HMS_mark2 feature map, Explicitly deferred by user, Implementation checklist, Implemented in HMS_mark2, Simulated or dependent

### Community 22 - "Portal Feature Distribution and Role Boundaries"
Cohesion: 0.25
Nodes (7): Administrator portal, Authentication surface, Doctor portal, Nurse portal, Overlaps and inconsistencies, Patient portal, Portal Feature Distribution and Role Boundaries

### Community 23 - "Revised Hospital Management System"
Cohesion: 0.22
Nodes (8): Current scope, Diagnostic AI artifacts, Existing work reused, Local code graph for development, Local invitation and password-reset simulation, Portals, Revised Hospital Management System, Setup

### Community 24 - "HMS_USER_OPERATION_GUIDE.md"
Cohesion: 0.29
Nodes (4): HMS_mark2: Remaining gaps, Automated checks, HMS_mark2 testing summary, Scope limits

### Community 25 - "Chapter 7: Patient portal"
Cohesion: 0.29
Nodes (7): 7.1 Register and sign in, 7.2 View or update profile, 7.3 Book an appointment, 7.4 Maintain history and measurements, 7.5 Upload and review reports, 7.6 Doctor directory, sharing, transfers, and history, Chapter 7: Patient portal

### Community 26 - "Database Entities, Relationships, and Ownership"
Cohesion: 0.29
Nodes (6): Data access boundaries, Database conventions, Database Entities, Relationships, and Ownership, Entity groups and portal ownership, Main foreign-key relationships, Modeling caveats

### Community 27 - "Diagnostic and AI integration"
Cohesion: 0.33
Nodes (5): Data and safeguards, Diagnostic and AI integration, Model configuration, Supplied notebook inspection, Verification

### Community 28 - "Chapter 2: Starting the application"
Cohesion: 0.40
Nodes (5): Chapter 2: Starting the application, First-time setup, Prerequisites, Run and stop, Startup checks and common errors

### Community 29 - "HMS Mark2 clinical ML research plan"
Cohesion: 0.40
Nodes (5): Candidate models and mathematics, Dataset and target inventory, Feature definitions and preprocessing, HMS Mark2 clinical ML research plan, Reproducible implementation

### Community 30 - "Portal Connections and Data Movement"
Cohesion: 0.40
Nodes (4): Communication mechanism, Disconnected or incomplete paths, Portal Connections and Data Movement, Verified connections

## Knowledge Gaps
- **7 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `admin.py`, `ValidationError`, `diagnostics.py`, `require_approved_doctor`, `Role`, `clinical.py`, `scribe.py`?**
  _High betweenness centrality (0.110) - this node is a cross-community bridge._
- **Are the 203 inferred relationships involving `User` (e.g. with `query_admin_access_history()` and `query_admin_audit_logs()`) actually correct?**
  _`User` has 203 INFERRED edges - model-reasoned connections that need verification._
- **Should `admin.py` be split into smaller, more focused modules?**
  _Cohesion score 0.08754740834386852 - nodes in this community are weakly interconnected._
- **Why does `ValidationError` connect `ValidationError` to `admin.py`, `diagnostics.py`, `User`, `require_approved_doctor`, `test_reports.py`, `Role`, `clinical.py`, `scribe.py`?**
  _High betweenness centrality (0.097) - this node is a cross-community bridge._
- **Are the 28 inferred relationships involving `ValidationError` (e.g. with `can_view_observation()` and `can_view_patient_profile()`) actually correct?**
  _`ValidationError` has 28 INFERRED edges - model-reasoned connections that need verification._
- **Should `ValidationError` be split into smaller, more focused modules?**
  _Cohesion score 0.06507547939616483 - nodes in this community are weakly interconnected._
- **Why does `PermissionDenied` connect `ValidationError` to `admin.py`, `diagnostics.py`, `User`, `require_approved_doctor`, `test_reports.py`, `Role`, `clinical.py`, `scribe.py`?**
  _High betweenness centrality (0.042) - this node is a cross-community bridge._