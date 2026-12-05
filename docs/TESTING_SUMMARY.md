# HMS_mark2 testing summary

**Run date:** 4 December 2026  
**Scope:** Diagnostic AI integration and workflow changes through schema v15. The focused diagnostics tests were rerun after the AI overlay storage and indefinite-permission migration changes.  
**Data:** Test fixtures use isolated temporary SQLite databases and synthetic records.

## Automated checks

From `HMS_mark2`:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
& ..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests -q
```

**Final full-suite result: 81 passed, 5 warnings in 539.79 seconds.** The 11 facility availability tests and focused diagnostic/migration checks also passed. Coverage includes result verification/release, correction versions, doctor access and revocation, a synthetic doctor-triggered prediction/review, restricted overlay reads, diabetes schema validation and migration of legacy result grants. The synthetic predictor used by tests is not a trained model. Warnings are SWIG/PyMuPDF deprecations.

## Scope limits

Automated tests do not validate clinical suitability, production security, external services, live speech transcription, trained ML performance, or external hospital exchange. The scribe is text-only; model training remains research work and the supplied folder has no trained artifacts. General appointment rescheduling outside approved-leave changes and external hospital exchange remain deferred. See `FEATURE_GAPS.md`, `ML_RESEARCH_PLAN.md`, and `DIAGNOSTIC_AI_INTEGRATION.md`.
