# Diagnostic and AI integration

## Scope and status

The Diagnostic AI Assistant is part of the existing Doctor Portal. The workflow reuses the current diagnostic service catalogue, referral and slot booking, `DiagnosticBooking`, `DiagnosticResult`, patient record, doctor-patient relationship, access grants, file storage and audit helpers. It adds a simulated Admin lab check-in/status flow; image and structured-reading uploads; result version history; result-specific patient permissions; model registry, analysis, prediction and doctor-review records; and a modular inference service. No external LIS, RIS, PACS or lab system is connected.

AI runs only after an approved doctor selects an authorized completed result and explicitly requests analysis. The service checks the active doctor-patient relationship, patient grant, sensitive-record grant when needed, booking/result state and model readiness. Permission is checked again immediately before loading data for inference. Revocation hides history and blocks further analysis and overlay access. A prediction is never written as a confirmed diagnosis.

## Supplied notebook inspection

The `Models_CodeFile` folder contains three notebooks, despite the prompt describing four:

| Notebook | Findings used by the integration | Current availability |
| --- | --- | --- |
| Lung MobileNet | Three labels: Normal, Lung Opacity, Viral Pneumonia. 256×256 RGB input. Notebook applies a sharpening kernel and scales channel index 2 by 1.25, then divides by 255. The notebook reports 0.9298 test accuracy, which is not clinical validation. | Not exported; no weights supplied. |
| DenseNet201 | 224×224 RGB, five outputs, but supplied outputs do not identify the class labels. Test evaluation used one batch and augmented input. | Deliberately blocked pending class labels, corrected full-test evaluation, comparison and artifact. |
| Diabetes Random Forest | Exact input fields: age, bmi, HbA1c_level, blood_glucose_level, hypertension, heart_disease, gender, smoking_history. Pipeline uses numeric scaling and categorical one-hot encoding; source recodes smoking categories. | Fitted pipeline not exported; no artifact supplied. |
| Brain Tumor candidate | No brain tumor notebook is present in the supplied folder, so architecture details, labels and preprocessing cannot be verified. | Blocked pending notebook, labels, preprocessing and trained artifact. |

No `.keras`, `.h5`, `.hdf5`, `.joblib`, `.pkl`, `.pt` or `.pth` trained model artifact is included. Therefore the UI correctly reports that no compatible activated model is available and produces no actual prediction. Do not activate an unverified artifact or infer labels from notebook names.

## Model configuration

Set `HMS_MODEL_DIR` to a private local directory (defaults to `HMS_mark2/models`). Place only a separately trained and verified artifact there, install the matching optional packages from `requirements-ml.txt`, and use Admin → Diagnostics to validate and activate it. Image input shape and registered output count are checked. The diabetes pipeline is checked for the exact feature columns. Activation is not a clinical-approval process.

## Data and safeguards

- Admin check-in is a local simulation with booked → checked-in → in-progress → completed → result-uploaded/cancelled status handling.
- Results can be image, structured laboratory readings, or text. Corrections create immutable result versions and audit entries.
- Image bytes, including optional Grad-CAM overlays, stay in private patient upload folders; only local paths are stored in the database.
- Diabetes readings require explicit units and model features; HbA1c and glucose values are cross-checked against the model input. No silent feature imputation is performed.
- The diabetes explainer uses local SHAP when installed; otherwise it labels Random Forest impurity importance as global rather than patient-specific. Contributions are not causal.
- Image explanation is optional. Grad-CAM failure does not suppress the model output. Heatmaps are visual model activations, not a clinical finding.
- The explanation text is deterministic and bounded to model output and metadata; there is no LLM diagnosis or treatment recommendation.
- Audit records track result activity, image reads, analysis request/completion/failure, overlay reads and doctor review.
- Use synthetic patient data in tests and demonstrations. This prototype has no clinical validation and is not a production medical device.

## Verification

Focused diagnostic workflow tests cover booking/check-in/result verification and release, correction version history, patient permission and revocation, doctor-triggered analysis, prediction persistence, review, private overlay reads, and exact diabetes feature validation. The test predictor is synthetic and does not represent a trained model.
