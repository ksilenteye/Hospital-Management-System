# Diagnostic and AI integration

## Scope and status

The Diagnostic AI Assistant is part of the existing Doctor Portal. It reuses Mark3's diagnostic catalogue, referral and booking, `DiagnosticBooking`, `DiagnosticResult`, patient record, doctor-patient relationship, access grants, private file storage, and audit helpers. Admin check-in/status updates, image and structured-reading uploads, version history, result-specific permissions, model registry, analysis, prediction, and doctor review remain in Mark3's service architecture. No external LIS, RIS, PACS, or lab system is connected.

Only an approved doctor may select an authorized completed result and explicitly request an analysis. Relationship, permission, sensitivity grant, result state, and active model checks remain in the analysis service. The prediction is reference material; it is not a confirmed diagnosis and cannot independently determine treatment.

## Integrated model inventory

Startup seeds these models as inactive in Mark3's existing `AIModelRegistry`. The legacy `diabetes_random_forest` entry is retained as an inactive compatibility placeholder; the fitted models below use distinct registry keys.

| Registry key | Artifact | Verified input / output contract | Runtime verification |
| --- | --- | --- | --- |
| brain_tumor_effnetb0 | `ML-model/brain/braintumor.keras` | Brain MRI candidate; BGR 150×150 raw 0–255; labels: glioma_tumor, no_tumor, meningioma_tumor, pituitary_tumor. | Loaded and synthetic forward pass tested with TensorFlow 2.18.1. |
| lung_resnet50 | `ML-model/Lung/resnet50_best.pt` | Chest X-ray candidate; RGB 320×320, dataset mean/std normalization; five labels in verified checkpoint order. | Strict load and synthetic forward pass tested. |
| lung_efficientnetv2_l | `ML-model/Lung/efficientnetv2_l_best.pt` | Chest X-ray candidate; timm `tf_efficientnetv2_l.in21k_ft_in1k` stock classifier; RGB 320×320, same dataset normalization and five checkpoint labels. | Strict load and synthetic forward pass tested. |
| diabetes_hist_gradient_boosting_default | `ML-model/diabitic/default_threshold_all_features.joblib` | Eight tabular fields; dataset class 1 threshold 0.50. | Loaded and synthetic prediction tested with NumPy 2.0.2 / scikit-learn 1.6.1. |
| diabetes_f2_optimized | `ML-model/diabitic/f2_optimized_all_features.joblib` | Same eight fields; dataset class 1 threshold 0.15713579648691908. | Loaded and synthetic prediction tested with NumPy 2.0.2 / scikit-learn 1.6.1. |

Diabetes inputs are age, bmi, HbA1c_level, blood_glucose_level, hypertension, heart_disease, gender, and smoking_history. The fitted encoder uses gender `Female`/`Male`/`Other` and smoking `No Info`/`current`/`ever`/`former`/`never`/`not current`. Existing form labels map to those categories. These outputs reproduce dataset flags, not clinical diagnoses. The additional diabetes artifacts remain available in the copied research folder but are not registered.

The synthetic predictions check model loading, expected input shape, preprocessing, output shape, and routing plumbing. They are not clinical samples, accuracy tests, or validation of the trained models. The brain training notebook combined original train/test folders before a later split, so its reported held-out metrics are not an independent test. Lung exact-hash screening does not establish patient-level separation or remove all transformed duplicates.

## Image input checks

The current image screens reject unreadable/unsupported files and obvious format, color, aspect, or contrast mismatches. Smoke checks rejected a colored image supplied as brain MRI and a chest image with an incompatible aspect ratio. These are heuristics, not trained anatomy classifiers. A grayscale image of an unrelated body part could pass. They do not guarantee that an upload is an MRI or chest X-ray; verify the image before analysis.

## Model configuration and dependencies

Artifacts are resolved from the project model directory or an explicit `HMS_MODEL_DIR` root. Install the optional packages in `requirements-ml.txt`; the exported diabetes pipelines require the compatible NumPy 2.x and scikit-learn 1.6.1 versions. TensorFlow on Windows also requires the Microsoft Visual C++ runtime in the system path. Model activation checks input/output schema but does not constitute clinical approval. Added registry models remain inactive until an administrator activates them.

## Data handling and safeguards

- Results can be image, structured laboratory readings, or text. Corrections create immutable result versions and audit entries.
- Image bytes and optional Grad-CAM overlays stay in private patient upload folders; only local paths are stored in the database.
- Diabetes readings require explicit units and model features; HbA1c and glucose are cross-checked against the model input. No silent feature imputation is performed.
- Diabetes feature explanations are bounded; any feature importance is not causal. Grad-CAM is an activation visualization, not a clinical finding.
- Analysis records retain their registry model relation and audit records include model key/version.
- Raw diagnostic results remain visible to the patient under the existing result workflow. AI predictions remain doctor-only reference material, and only doctor-approved analysis may be shown to the patient. AI does not independently publish a diagnosis.
- Use synthetic patient data in tests and demonstrations. This prototype has no clinical validation and is not a production medical device.

## Verification

The full Mark3 suite passed: 82 tests. The targeted Phase 1 regression set passed: 8 tests, including positive assigned-nurse access and denial for an unassigned nurse. Actual artifact loading and synthetic forward predictions passed for all five registry models. Details and runtime limitations are in `ML_MODEL_MIGRATION_REPORT.md`.
