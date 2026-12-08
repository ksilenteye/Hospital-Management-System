# HMS-Mark3 Phase 1 migration report

Status: **Phase 1 complete. Phase 2 has not started.** This report records model artifact checks separately from clinical validation.

## Scope and preserved architecture

- Source: `C:/Users/Hp/Desktop/hospital-management-system/HMS_mark2/ML-model/`.
- Destination: `C:/Users/Hp/Desktop/HMS-Mark3/`.
- Pre-migration archive: `C:/Users/Hp/Desktop/HMS-Mark3-pre-migration-backup-20261208.zip`.
- Mark3 SQLAlchemy tables, ORM models, and service architecture were retained. The source's schema/database implementation was not copied over.
- All added registry records remain inactive until an administrator explicitly activates a verified artifact.

## Files merged or updated

- `hms/db.py` — seeds inactive brain, lung, diabetes models in Mark3's current registry; keeps the legacy `diabetes_random_forest` placeholder for compatibility.
- `hms/ml/inference.py` — adds strict artifact loading, model-specific preprocessing and inference, diabetes thresholds/categories, and image sanity screens. Checkpoint label order is checked against registry labels.
- `hms/services/diagnostic_ai.py` — routes compatible candidates by diagnostic modality and required input.
- `hms/services/diagnostics.py` — imports the source's compatible result-validation and model activation functions into Mark3's service pattern.
- `hms/ui/admin.py`, `hms/ui/doctor.py` — model management and clinician-selected analysis UI; default diabetes threshold text now follows the HistGradientBoosting key.
- `requirements-ml.txt` — optional inference stack pins NumPy 2.x, scikit-learn 1.6.1, TensorFlow 2.18.x and timm, alongside image/PyTorch dependencies.
- `tests/test_appointments.py` — assigns the nurse in the positive booking-queue fixture and preserves a denial test for an unassigned nurse.
- `docs/DIAGNOSTIC_AI_INTEGRATION.md` — current artifact and verification notes.

## Artifact contracts and verification

| Model | Artifact and verified contract | Load / inference check |
| --- | --- | --- |
| Brain EfficientNetB0 | `ML-model/brain/braintumor.keras`; input `(150,150,3)`, OpenCV BGR order, raw 0–255 values; four output classes in training notebook order: `glioma_tumor`, `no_tumor`, `meningioma_tumor`, `pituitary_tumor`. | Loaded with TensorFlow 2.18.1; synthetic-format forward pass returned four scores. |
| Lung ResNet50 | `ML-model/Lung/resnet50_best.pt`; torchvision ResNet50 with five-class output; `(320,320)` RGB, dataset mean `0.49495694` and std `0.24466455`; checkpoint class order was checked. | Strict state-dict load passed; synthetic forward pass returned five scores. |
| Lung EfficientNetV2-L | `ML-model/Lung/efficientnetv2_l_best.pt`; `timm` model `tf_efficientnetv2_l.in21k_ft_in1k`, stock five-class classifier (the separate custom-head notebook is not this checkpoint); same `(320,320)` RGB dataset normalization and checkpoint class order. | Strict state-dict load passed; synthetic forward pass returned five scores. |
| Diabetes default | `ML-model/diabitic/default_threshold_all_features.joblib`; serialized pipeline; threshold 0.50; dataset classes 0/1. | Loaded with NumPy 2.0.2 and scikit-learn 1.6.1; one synthetic tabular prediction returned two class scores. |
| Diabetes F2 | `ML-model/diabitic/f2_optimized_all_features.joblib`; same pipeline schema; threshold `0.15713579648691908`; dataset classes 0/1. | Loaded with NumPy 2.0.2 and scikit-learn 1.6.1; one synthetic tabular prediction returned two class scores. |

Both diabetes artifacts contain fields `age`, `bmi`, `HbA1c_level`, `blood_glucose_level`, `hypertension`, `heart_disease`, `gender`, and `smoking_history`. Encoder categories were inspected: gender `Female`, `Male`, `Other`; smoking history `No Info`, `current`, `ever`, `former`, `never`, `not current`. Existing form labels map `Not recorded` to `No Info`, `non-smoker` to `never`, and `past_smoker` to `former`. The positive output is the dataset's diabetes flag, not a clinical diagnosis.

## Artifact fingerprints

SHA-256 values identify the exact copied files checked during this migration:

| Artifact | Size (bytes) | SHA-256 |
| --- | ---: | --- |
| `ML-model/brain/braintumor.keras` | 49,315,981 | `7da35107163b36b13d7e3a1eb8b616f719c810bb507f2f8ec14395d6383a734e` |
| `ML-model/Lung/resnet50_best.pt` | 94,393,251 | `844ccce64e21a23b08693025d21319bb25b0c31fbf04b860a0999534ab3297fb` |
| `ML-model/Lung/efficientnetv2_l_best.pt` | 471,583,943 | `ffd27eaeed163e119225853e4441c2853dbbf34a26f9e42afa4c9d9adc2ca313` |
| `ML-model/diabitic/default_threshold_all_features.joblib` | 330,726 | `0a6a88e89212207b7a1043de4ec6c80cfa600a3626e22ccbeb49b8517702f51e` |
| `ML-model/diabitic/f2_optimized_all_features.joblib` | 330,726 | `3537bc9f2eeffe74a239e7a1aaf3413f65307bb80fd1598c9f944330f8fdb744` |

## Code and workflow verification

- Model loading passed for all five registered artifacts in an isolated temporary runtime.
- Synthetic non-clinical inference passed through the production adapters for brain MRI, both lung models, and both diabetes models. These outputs verify software shape, preprocessing, and prediction plumbing only; they are not measures of model accuracy or clinical validity.
- Basic image sanity tests rejected a colored image presented to the brain MRI analyzer and a chest image with an incompatible aspect ratio. These checks are format/contrast/aspect heuristics, not reliable anatomy classifiers. A grayscale image of another body part could still pass; use only correct diagnostic inputs and do not treat these screens as medical image validation.
- Mark3 stores the prediction's model foreign key and writes the model key/version to the audit record. The registry class labels and preprocessing version remain linked to the analysis.
- Focused regression tests: **8 passed**, including assigned-nurse queue access, denial for an unassigned nurse, and diabetes category validation.
- Full test suite: **82 passed**, 5 third-party deprecation warnings.
- Python AST parsing was run on the updated source files; no syntax errors were found.

## Important run-time and research limits

- The isolated Windows test host did not have the Microsoft Visual C++ runtime in its system path. TensorFlow was loaded for verification by temporarily adding an existing runtime DLL directory to that test process only; no system runtime was installed or changed. A machine running the brain model needs the supported Visual C++ runtime available to TensorFlow.
- The brain notebook combined original train and test folders before its later split, so its evaluation is not an independent held-out estimate.
- The lung notebook/script documents exact-hash duplicate screening, but not transformed-image or patient-level overlap checks.
- The synthetic images are not representative medical samples. The added sanity screens do not guarantee that an image is an MRI or chest X-ray.
- Models remain inactive; no AI output is independently released as a diagnosis. Raw result, AI reference, and doctor-approved analysis visibility rules are preserved for Phase 2.

## Phase 1 closeout

Diagnostic code merge, registry and adapter integration, artifact loading, category and checkpoint-label verification, inference plumbing checks, relevant tests, and this migration report are complete. **No Phase 2 audit corrections were implemented.**
