# HMS_mark2 implementation plan and status

| Phase | Scope | Status |
|---|---|---|
| P0 | Preserve four portals, authentication, database and service boundaries | Complete |
| P1 | Invitations/password workflows, patient identity review, duplicate review | Implemented; safe account merge remains deferred |
| P2 | Encounter-linked clinical reports and versioned prescriptions | Implemented; medicine safety checks and cross-doctor sharing remain gaps |
| P3 | Nurse medication event log, tasks, handovers, notifications | Implemented; no automated medication schedule |
| P4 | Doctor calendar, recurring/date-specific hours, slot capacity, check-in/out, rooms, leave, appointment rescheduling | Management-owned weekly/date schedules, doctor-selected capacity above Admin minimum, attendance-only check-in/out, leave requests/approval with patient-confirmed replacement choices, and ward-round visits implemented; general rescheduling deferred |
| P5 | Wards, beds, admission, transfer, discharge | Implemented with append-only history and role-scoped access |
| P6 | Diagnostic catalogue/referral/booking/result workflow | Implemented; technical results are text-only and doctor verified |
| P7 | Privacy request inbox, sensitivity classes, restricted access | Implemented with request review, purpose, expiry, and audit; emergency grants remain separate and do not override restricted-record permission |
| P8 | Clinical scribe | Consent and clinician-reviewed extraction mock implemented; no audio/ASR service |
| P9 | Clinical ML | Seven task-specific research scaffolds documented; no training/deployment/validation |
| P10 | External institution exchange | Deferred at user direction |

Database schema version: 13. Migrations are additive SQLite startup migrations; back up the database before upgrading.

## Next research and engineering work

For ML, obtain permitted datasets and verify licenses/access; define cohorts, labels, exclusions, missingness, and leakage controls; establish group-aware train/validation/test splits; compare logistic regression, trees, random forests, SVM, gradient boosting and task-appropriate image/NLP models; evaluate sensitivity, specificity, precision, F1, ROC AUC, calibration/Brier score, confidence intervals, and subgroup performance; freeze artifacts and document external validation before any deployment discussion. PCA remains an optional fold-contained dimensionality-reduction comparison for suitable tabular features, never a substitute for clinical validation. See `docs/ML_RESEARCH_PLAN.md`.
