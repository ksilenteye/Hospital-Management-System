# HMS_mark2: Remaining gaps

The following limits remain after the current implementation. General appointment rescheduling and external hospital exchange remain deferred; patient-confirmed changes for appointments affected by approved leave are implemented.

| Area | Current limit |
|---|---|
| Appointment workflow | Management publishes weekly/date-specific schedules and capacity minimums; doctors record attendance, choose capacity above the minimum, and submit leave requests. Admin approval removes affected future slots and notifies existing patients to choose a same-doctor replacement time or another doctor at the original time. Patients confirm changes; no automatic transfer occurs. General rescheduling remains deferred. |
| External exchange | No verified external hospitals, transport, or minimum-necessary export workflow. Deferred. |
| Diagnostic results | Admin enters technical result text; a doctor verifies/releases it. No file attachment, lab instrument, or external lab integration. |
| Scribe | Text-only mock; no mic capture, audio storage/playback, ASR, retention service, or AI. |
| Emergency access | Requires Admin approval; there is no immediate fallback if no Admin is available. Restricted/highly restricted records still need their separate patient permission. |
| Machine learning | Seven documented tasks and optional research scaffolds exist; no datasets bundled, training run, model artifact, deployment, or clinical validation. |
| Medication | No generated schedules/due-dose management or drug interaction/allergy validation. |
| Patient merge | Manual possible-duplicate review only; merge remains disabled until all references can be safely reconciled. |
| Document permissions | Cross-doctor sharing for encounter-authored reports and prescriptions remains pending. |
| Production | Email delivery and production-grade operational/security configuration are not provided. Use synthetic data only. |

Passing tests or a local demonstration does not establish clinical suitability, security certification, or production readiness.
