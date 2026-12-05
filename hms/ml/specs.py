from __future__ import annotations

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class TaskSpec:
    key: str
    display_name: str
    task_type: str
    target_definition: str
    dataset_source: str
    candidate_models: tuple[str, ...]
    required_features: tuple[str, ...] = ()
    status: str = "scaffold_only"


TASKS = {
    "clinical_note_extraction": TaskSpec(
        "clinical_note_extraction", "Clinical note transcription and extraction", "sequence_labeling",
        "Clinician-annotated spans/fields for symptoms, duration, history, medications, allergies, exam, follow-up and nursing suggestions; audio-to-text additionally needs a licensed audio corpus.",
        "MIMIC-IV-Note (PhysioNet, credentialed access; each researcher must meet requirements and sign the dataset agreement)",
        ("ASR transformer", "Clinical BERT NER", "token classification", "sequence-to-structure"),
    ),
    "chest_xray": TaskSpec(
        "chest_xray", "Chest X-ray multi-label analysis", "multi_label_image_classification",
        "NIH ChestX-ray14 text-mined finding labels; weak labels are noisy and are not confirmed diagnoses.",
        "NIH Clinical Center ChestX-ray14 repository; attribution and original paper citation required",
        ("CNN", "ResNet", "DenseNet", "EfficientNet"),
    ),
    "heart_disease": TaskSpec(
        "heart_disease", "Heart disease classification", "binary_classification",
        "UCI Heart Disease processed Cleveland target: target 0 versus targets 1–4; report source-specific limitations.",
        "UCI Heart Disease dataset 45; 303 Cleveland records, 13 commonly used features, missing values present",
        ("LogisticRegression", "DecisionTree", "RandomForest", "SVM", "GradientBoosting", "XGBoost"),
        ("age", "sex", "cp", "trestbps", "chol", "fbs", "restecg", "thalach", "exang", "oldpeak", "slope", "ca", "thal"),
    ),
    "heart_failure": TaskSpec(
        "heart_failure", "Heart failure follow-up classification", "binary_classification",
        "UCI Heart Failure Clinical Records DEATH_EVENT target during follow-up among people already diagnosed with heart failure; this is not an HF diagnosis task.",
        "UCI Heart Failure Clinical Records dataset 519; 299 records, 12 features",
        ("LogisticRegression", "DecisionTree", "RandomForest", "SVM", "GradientBoosting", "XGBoost"),
        ("age", "anaemia", "creatinine_phosphokinase", "diabetes", "ejection_fraction", "high_blood_pressure", "platelets", "serum_creatinine", "serum_sodium", "sex", "smoking", "time"),
    ),
    "diabetes": TaskSpec(
        "diabetes", "Diabetes classification", "binary_classification",
        "Pima dataset Outcome from diagnostic measurements; population is restricted to women of Pima heritage aged 21+ and does not represent a general population.",
        "Pima Indians Diabetes dataset originating from NIDDK, distributed through the UCI repository mirror; source/license review required before redistribution",
        ("LogisticRegression", "DecisionTree", "RandomForest", "SVM", "GradientBoosting", "XGBoost"),
        ("Pregnancies", "Glucose", "BloodPressure", "SkinThickness", "Insulin", "BMI", "DiabetesPedigreeFunction", "Age"),
    ),
    "chronic_kidney_disease": TaskSpec(
        "chronic_kidney_disease", "Chronic kidney disease classification", "binary_classification",
        "UCI CKD class label (ckd versus notckd); clinical laboratory and categorical values require unit/value mapping and missingness review.",
        "UCI Chronic Kidney Disease dataset 336; 400 records, 24 features, missing values present",
        ("LogisticRegression", "DecisionTree", "RandomForest", "SVM", "GradientBoosting", "XGBoost"),
        ("age", "bp", "sg", "al", "su", "rbc", "pc", "pcc", "ba", "bgr", "bu", "sc", "sod", "pot", "hemo", "pcv", "wc", "rc", "htn", "dm", "cad", "appet", "pe", "ane"),
    ),
    "liver_disease": TaskSpec(
        "liver_disease", "Liver disease classification", "binary_classification",
        "UCI ILPD disease/no-disease label; small, geographically specific cohort and class imbalance require reporting.",
        "UCI ILPD dataset 225; about 583 records and 10 features",
        ("LogisticRegression", "DecisionTree", "RandomForest", "SVM", "GradientBoosting", "XGBoost"),
        ("Age", "Gender", "Total_Bilirubin", "Direct_Bilirubin", "Alkaline_Phosphotase", "Alamine_Aminotransferase", "Aspartate_Aminotransferase", "Total_Protiens", "Albumin", "Albumin_and_Globulin_Ratio"),
    ),
}


def get_task_spec(key: str) -> TaskSpec:
    try:
        return TASKS[key]
    except KeyError as exc:
        raise ValueError(f"Unknown research task: {key}") from exc


def validate_sample(key: str, sample: dict) -> dict:
    spec = get_task_spec(key)
    if not isinstance(sample, dict):
        raise ValueError("Model input must be a feature mapping.")
    if not sample:
        raise ValueError("At least one feature is required.")
    cleaned = {}
    for name, value in sample.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Feature names must be non-empty strings.")
        if value is None:
            raise ValueError(f"Feature {name} is missing.")
        if isinstance(value, bool):
            cleaned[name] = value
        elif isinstance(value, (int, float)):
            if not isfinite(float(value)):
                raise ValueError(f"Feature {name} must be finite.")
            cleaned[name] = value
        elif isinstance(value, str) and value.strip():
            cleaned[name] = value.strip()
        else:
            raise ValueError(f"Feature {name} must be a finite number or non-empty category.")
    if spec.required_features:
        absent = set(spec.required_features) - set(cleaned)
        if absent:
            raise ValueError("Missing required model features: " + ", ".join(sorted(absent)))
        extra = set(cleaned) - set(spec.required_features)
        if extra:
            raise ValueError("Unknown model features: " + ", ".join(sorted(extra)))
    return cleaned
