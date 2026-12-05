# Current Functional Coverage by HIS Category

This factual inventory supports later comparison; it is not a recommendation. “Missing” means no supporting feature/model/service was found in this repository.

| Category | Implemented | Partial or elsewhere | Missing / unverified |
|---|---|---|---|
| Patient Administration | Self-registration, patient code/profile, identity status/review, duplicate candidate review | Identity proofing is manual; duplicate resolution is human | ID document workflow, full MPI merge/reconciliation UNVERIFIED |
| OPD | Doctor directory, appointments, arrival/ready queue, encounter status, reports/prescriptions | Nurse operates queue; admin assigns rooms | OPD billing, kiosk, queue wait-time display, referral desk not found |
| IPD | Facilities/wards/beds, admit, bed transfer, discharge summary/history, ward-round schedule | Admin performs bed operations; scoped patient/doctor/nurse reads | Census/turnover, nursing care plan bundle, discharge medication reconciliation not found |
| Doctor and Clinical Management | Onboarding/approval, workplace, specialty, encounters, referrals, transfers, critical acknowledgment | Admin authors schedule; doctor sets capacity above minimum | Credential-source verification, productivity billing, external signature tools not found |
| Nursing Management | Accounts, patient assignments, task types/tasks, observations, handovers, administration log | Task type is a label; no timed eMAR | Rostering, barcode medication administration, care-plan engine not found |
| Appointment and Scheduling | Management schedules/exceptions, capacity, conflict checks, attendance, leave/rescheduling | Patient chooses replacement; in-app notification only | Live push, external calendar, payment-linked booking, automated follow-up not found |
| EMR/EHR | Patient history, observations/versioning/review, clinical entries, reports/prescriptions, uploads/access history | Distinct record types and permissions; extraction/scribe need human review | Unified longitudinal chart, standards-based exchange, reconciliation not found |
| Laboratory and Diagnostics | Lab/imaging service and slots, referral/booking, Admin check-in, image/structured/text results with corrections, patient history/permissions, doctor verification/release and optional manual AI analysis | Simulated local lab workflow; AI depends on separately supplied verified model artifacts | LIS, specimen labels, analyzer, coded results, PACS/RIS not found |
| Pharmacy and Medication | Catalogue, prescription version/finalize, nurse administration event | Administration log only | Dispensing, inventory, procurement, interaction checks, claims/refills not found |
| Billing and Financial | None found | Service events are not priced | Charges, tariff, invoice, payment, insurance, refund, ledger not found |
| Hospital Administration | Facilities, departments, rooms, wards/beds, doctor workplace, staff/accounts, schedules, audit | FacilityRequest model/service has no verified current navigation | Procurement, HR/payroll, maintenance, supplies not found |
| Security and Access | Password hashing, roles, account states, approval, session invalidation, grants/expiry/revocation, audit | Several grant systems; deployment/database security UNVERIFIED | MFA, SSO, external immutable audit, retention management not found |
| Emergency and Critical Care | Emergency record-access request/approval/disclosure/review; rule-based critical observation alert | Not an ED care workflow; no bypass if admin unavailable | Triage, ambulance, resuscitation, ICU/device monitoring not found |
| Reporting and Analytics | Admin counts/recent audit; access history; extraction review | Basic metrics only | Financial/clinical BI, export scheduler, warehouse not found |
| Communication and Notifications | In-app rows for selected events, read state | No instant push; EMAIL/SMS only mock; deadline helper is not a scheduler | Live email/SMS, chat, delivery receipts/retry, communication preferences not found |

## Cross-category caveats

“Laboratory” and “imaging” are DiagnosticService type values, not external system connections. ML specs and optional evaluator are research scaffolding; the inference service is wired to a doctor-triggered, artifact-backed workflow, but no weights are supplied. Optional PCA appears in tabular experiment code and is not a deployed clinical capability. OCR results are candidates requiring review. The application labels itself an academic prototype, not a clinical/emergency-care system.

Evidence: portal/service inventory and 08_EVIDENCE_INDEX.md.
