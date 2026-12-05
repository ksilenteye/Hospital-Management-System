# HMS_mark2 feature map

| Area | Current state | Notes |
| --- | --- | --- |
| Authentication and roles | Implemented | Admin, doctor, nurse, patient; invitation/reset email remains simulated |
| Appointments and staff calendar | Implemented with leave-triggered patient choices | Management-owned schedules and rooms; doctor chooses capacity above Admin minimum and records attendance/requests leave; approved leave notifies booked patients and offers same-doctor time or another doctor at original time; no automatic transfer |
| Inpatient operations | Implemented | Ward/bed setup, admission, transfers, discharge summary/history; scoped access |
| Diagnostics | Implemented with limits | Catalogue, check-in lifecycle, booking, image uploads, structured lab readings, version-preserving corrections, patient result history/permissions, doctor verification/release; no external lab connection |
| Diagnostic AI support | Workflow implemented; model artifacts blocked | Doctor-triggered assistant, explicit consent/scope rechecks, registry, versioned prediction/review/audit, local explainability metadata, optional private Grad-CAM overlay; supplied folder contains no saved trained artifacts and lacks the Brain Tumor notebook, so no live prediction is currently available |
| Privacy and sensitive records | Implemented | Patient request inbox, three levels, purpose/expiry scoped record grants |
| Internal emergency access | Implemented with limits | Doctor requests scoped access; Admin selects reports/observations, the system creates and displays Grant ID, post-access review and in-system disclosure audit; no no-Admin fallback |
| Doctor invitation setup | Implemented with limits | Standalone token page displays invited email and post-acceptance Doctor Code; Admin approval remains required and email delivery is not configured |
| Clinical reports and prescriptions | Implemented | Versioned drafts/finals and amendments; cross-doctor sharing gaps remain |
| Nursing operations | Implemented | Tasks, observation, medication event log, handover, notifications; schedules not generated |
| Clinical scribe | Mock only | Consent, manual transcript, labeled extraction, clinician approval/audit; no audio or ASR |
| ML research | Scaffolds plus gated inference integration | Notebooks inspected and inference adapters/registry added; no trained artifacts supplied or models clinically validated, so model activation is blocked until verified artifacts are installed |
| External hospital exchange | Deferred by user | No institution verification or external data transport |

See [the implementation checklist](IMPLEMENTATION_CHECKLIST.md), [user guide](docs/HMS_USER_OPERATION_GUIDE.md), and [ML research plan](docs/ML_RESEARCH_PLAN.md) for operational details and limitations.
