# HMS Mark2 clinical ML research plan

**State:** research pipeline scaffolds and an artifact-backed, doctor-triggered inference workflow are present. No model was trained in this project, no supplied model artifact is available, and no clinical validation is claimed. Inference remains unavailable until compatible artifacts are separately supplied and verified. Download/credential datasets separately and review their licenses and cohort definitions before use. HMS application records must never be silently used as training data.

## Dataset and target inventory

| Separate task | Candidate dataset and source | Target | Data/label cautions |
|---|---|---|---|
| Clinical note transcription and extraction | [MIMIC-IV-Note, PhysioNet](https://physionet.org/content/mimic-iv-note/2.1/); access requires individual credentialing and the dataset agreement | Human-annotated token spans and structured fields: symptoms, duration, severity, history, medications, allergies, exam, follow-up and nursing suggestions. ASR requires a separately licensed audio dataset. | De-identified notes remain controlled data. Each researcher needs access; do not submit credentialed notes to external LLM APIs. The current scribe in HMS is a labeled-text mock, not speech transcription. |
| Chest X-ray multi-label classification | [NIH Clinical Center ChestX-ray14](https://nihcc.app.box.com/v/ChestXray-NIHCC) | 14 image-level finding labels, with an explicit multi-label target per image | Labels are text-mined and weak; `No Finding` handling, patient-level split and projection/device subgroup analysis must be reviewed. An image label is not a diagnosis. |
| Heart disease | [UCI Heart Disease, dataset 45](https://archive.ics.uci.edu/dataset/45/heart) | Cleveland target `num`: define binary `0` versus `1–4` before training; retain a separate multiclass experiment if justified | 303 Cleveland cases, 13 commonly used features, missing values. Dataset is small and old. |
| Heart failure | [UCI Heart Failure Clinical Records, dataset 519](https://archive.ics.uci.edu/dataset/519/heart%2Bfailure%2Bclinical%2Brecords) | `DEATH_EVENT` follow-up mortality among patients already diagnosed with heart failure | This is a prognosis/follow-up outcome, not heart-failure diagnosis. 299 records; outcome horizon/censoring and leakage require review. |
| Diabetes | Pima Indians Diabetes legacy dataset (source/access/license verification required before use) | `Outcome` binary label | 768 observations restricted to women aged 21 or older of Pima heritage. Features include pregnancy count, glucose (2-hour OGTT), blood pressure, skin thickness, insulin, BMI, pedigree score, and age. Do not generalize this cohort to all patients. |
| Chronic kidney disease | [UCI CKD, dataset 336](https://archive.ics.uci.edu/dataset/336/chronic+kidney+disease) | `class`: CKD versus not-CKD | 400 records, 24 features, mixed numeric/categorical values and missingness. Units and categorical encodings need source verification. |
| Liver disease | [UCI ILPD, dataset 225](https://archive.ics.uci.edu/dataset/225/ilpd) | Source class label: liver patient versus non-liver patient | About 583 records and 10 features, geographically specific cohort and class imbalance. Verify label coding and units from the source files. |

MIMIC requires individual PhysioNet credentialing and a data-use agreement; access is not bundled with this project. [PhysioNet access requirements](https://mimic.mit.edu/docs/faq/how-to-get-access.html). NIH identifies ChestX-ray14 as a de-identified image collection and specifies attribution to its repository and original paper. [NIH dataset information](https://docs.cloud.google.com/healthcare-api/docs/resources/public-datasets/nih-chest). UCI pages document cohort size, features, targets, and licenses for the tabular candidates.

## Feature definitions and preprocessing

Keep a versioned feature dictionary per task containing source field, meaning, unit, allowed values, missing-value codes, and target construction. Never combine diseases into one target or reuse a preprocessing pipeline across tasks.

1. Validate schema, units, label encoding, duplicates, missing values, and patient identifiers before modeling. Remove identifiers from predictors; use patient IDs only for grouped splitting.
2. Split by patient before fitting imputers, category encoders, scalers, PCA, feature selection, resampling, or augmentation. Use a held-out test set once and cross-validation within the training data. For repeated visits/images, use group-aware folds.
3. Summarize missingness and clinically meaningful outliers. Confirm impossible values against source documentation. Do not clip or delete outliers without a documented rule and sensitivity analysis.
4. Impute numeric and categorical features inside each training fold; one-hot encode nominal categories; scale continuous features for Logistic Regression and SVM. Tree ensembles generally do not need scaling, but must use the same fold-safe imputations.
5. Report imbalance by class. Compare class weighting and training-fold-only resampling; never resample before the split.
6. PCA is optional for tabular numeric analysis and not a default for sparse categories or clinical image pixels. For centered/scaled training matrix `X`, compute `C = XᵀX/(n−1)`, eigendecompose `C = VΛVᵀ`, choose the smallest `k` meeting a predeclared cumulative variance threshold, then project `Z = (X−μ)V_k`. Fit `μ`, scaling, and `V_k` only within training folds. Compare performance and calibration with and without PCA; PCA is not feature selection and component loadings need interpretation.

## Candidate models and mathematics

For binary tabular tasks, compare Logistic Regression, Decision Tree, Random Forest, SVM, Gradient Boosting, and XGBoost where installed and licensed. For the image task, compare a small CNN, ResNet, DenseNet, and EfficientNet with patient-level partitions and multi-label loss. For note extraction, compare tokenization plus Clinical NER/transformer sequence labeling; ASR and extraction remain separate components.

For Logistic Regression, estimate `p(y=1|x)=σ(β₀+βᵀx)` with `σ(z)=1/(1+e^(−z))`; tune regularization only inside training folds. PCA projection is `z=(x−μ)V_k`. Report threshold-dependent confusion counts `TP, FP, TN, FN`; calculate sensitivity `TP/(TP+FN)`, specificity `TN/(TN+FP)`, precision `TP/(TP+FP)`, and F1 `2·precision·sensitivity/(precision+sensitivity)`. Also report accuracy, ROC AUC, Brier loss/calibration, confidence intervals, and per-group metrics. Accuracy alone must not select a medical model.

## Reproducible implementation

- `hms/ml/specs.py`: independent task definitions, source/target descriptions, and input validation.
- `hms/ml/tabular.py`: optional fold-safe preprocessing, patient-group split support, multiple candidate estimators, grid search, PCA option, and held-out metrics/artifact export.
- `hms/ml/images.py`: image validation and CNN/ResNet/DenseNet/EfficientNet architecture constructors.
- `hms/ml/clinical_notes.py`: local-only tokenizer adapter hook and entity/pipeline inventory.
- Install optional libraries separately with `pip install -r requirements-ml.txt`. Do not install research dependencies into the normal HMS runtime unless needed.
- No dataset, model artifact, API key, or synthetic clinical training set ships in HMS Mark2. A trained artifact cannot be produced until dataset access, target review, and research governance are complete.
