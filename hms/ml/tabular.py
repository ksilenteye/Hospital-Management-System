"""Optional research training utilities; install requirements-ml.txt before use."""
from __future__ import annotations

import json
from pathlib import Path

from hms.ml.specs import TASKS, get_task_spec


def _sklearn():
    try:
        import numpy as np
        import pandas as pd
        from sklearn.compose import ColumnTransformer
        from sklearn.decomposition import PCA
        from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import (accuracy_score, brier_score_loss, confusion_matrix,
                                     f1_score, precision_score, recall_score, roc_auc_score)
        from sklearn.model_selection import (GridSearchCV, GroupKFold, GroupShuffleSplit,
                                             StratifiedKFold, cross_val_score, train_test_split)
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import OneHotEncoder, StandardScaler
        from sklearn.svm import SVC
        from sklearn.tree import DecisionTreeClassifier
    except ImportError as exc:
        raise RuntimeError("Install the optional research dependencies from requirements-ml.txt.") from exc
    return locals()


def evaluate_tabular_candidate(task_key: str, frame, target, *, group_ids=None,
                               use_pca: bool = False, output_dir: str | Path | None = None):
    """Train/evaluate only after a dataset and target have been reviewed by a researcher.

    The pipeline keeps imputation, scaling, one-hot encoding and optional PCA inside
    cross-validation folds to prevent preprocessing leakage. Group IDs should be patient IDs.
    """
    spec = get_task_spec(task_key)
    sk = _sklearn()
    np, pd = sk["np"], sk["pd"]
    if task_key not in {"heart_disease", "heart_failure", "diabetes", "chronic_kidney_disease", "liver_disease"}:
        raise ValueError("This tabular evaluator does not accept image or clinical-text tasks.")
    if not isinstance(frame, pd.DataFrame) or frame.empty or len(target) != len(frame):
        raise ValueError("Provide non-empty tabular features and a matching target vector.")
    if len(set(target)) != 2:
        raise ValueError("These task specifications require an explicit binary target mapping before training.")
    if group_ids is not None and len(group_ids) != len(frame):
        raise ValueError("Patient group IDs must align one-to-one with rows.")
    if "patient_id" in frame.columns or "subject_id" in frame.columns:
        raise ValueError("Remove identifiers from model features and pass patient IDs via group_ids.")

    numeric = list(frame.select_dtypes(include=["number", "bool"]).columns)
    categorical = [c for c in frame.columns if c not in numeric]
    numeric_pipe = sk["Pipeline"]([("imputer", sk["SimpleImputer"](strategy="median")),
                                   ("scale", sk["StandardScaler"]())])
    categorical_pipe = sk["Pipeline"]([("imputer", sk["SimpleImputer"](strategy="most_frequent")),
                                        ("encode", sk["OneHotEncoder"](handle_unknown="ignore"))])
    prep = sk["ColumnTransformer"]([("numeric", numeric_pipe, numeric),
                                    ("categorical", categorical_pipe, categorical)], sparse_threshold=0)
    models = {
        "LogisticRegression": sk["LogisticRegression"](max_iter=3000, class_weight="balanced"),
        "DecisionTree": sk["DecisionTreeClassifier"](class_weight="balanced", random_state=42),
        "RandomForest": sk["RandomForestClassifier"](n_estimators=300, class_weight="balanced", random_state=42),
        "SVM": sk["SVC"](probability=True, class_weight="balanced", random_state=42),
        "GradientBoosting": sk["GradientBoostingClassifier"](random_state=42),
    }
    try:
        from xgboost import XGBClassifier
        models["XGBoost"] = XGBClassifier(eval_metric="logloss", random_state=42)
    except ImportError:
        pass
    if group_ids is None:
        min_class_count = int(pd.Series(target).value_counts().min())
        if min_class_count < 3:
            raise ValueError("At least three cases per class are needed for train/test and cross-validation.")
        x_train, x_test, y_train, y_test = sk["train_test_split"](
            frame, target, test_size=0.2, random_state=42, stratify=target)
        groups_train = None
        train_min_class = int(pd.Series(y_train).value_counts().min())
        if train_min_class < 2:
            raise ValueError("Training split has too few cases per class for cross-validation.")
        cv = sk["StratifiedKFold"](n_splits=min(5, train_min_class),
                                   shuffle=True, random_state=42)
    else:
        splitter = sk["GroupShuffleSplit"](n_splits=1, test_size=0.2, random_state=42)
        train_idx, test_idx = next(splitter.split(frame, target, groups=group_ids))
        x_train, x_test = frame.iloc[train_idx], frame.iloc[test_idx]
        y_train, y_test = pd.Series(target).iloc[train_idx], pd.Series(target).iloc[test_idx]
        groups_train = pd.Series(group_ids).iloc[train_idx]
        folds = min(5, groups_train.nunique())
        if folds < 2 or y_train.nunique() != 2 or y_test.nunique() != 2:
            raise ValueError("Group split must retain both classes and at least two training groups.")
        cv = sk["GroupKFold"](n_splits=folds)

    outputs = {}
    grids = {
        "LogisticRegression": {"model__C": [0.1, 1.0, 10.0]},
        "DecisionTree": {"model__max_depth": [None, 3, 6]},
        "RandomForest": {"model__max_depth": [None, 5, 10], "model__min_samples_leaf": [1, 3]},
        "SVM": {"model__C": [0.1, 1.0, 10.0], "model__kernel": ["rbf", "linear"]},
        "GradientBoosting": {"model__n_estimators": [100, 200], "model__learning_rate": [0.03, 0.1]},
        "XGBoost": {"model__n_estimators": [100, 200], "model__max_depth": [3, 5]},
    }
    for name in spec.candidate_models:
        model = models.get(name)
        if model is None:
            continue
        steps = [("preprocess", prep)]
        if use_pca:
            steps.append(("pca", sk["PCA"](n_components=0.95, svd_solver="full")))
        steps.append(("model", model))
        pipeline = sk["Pipeline"](steps)
        search = sk["GridSearchCV"](pipeline, grids.get(name, {}), cv=cv,
                                    scoring="balanced_accuracy", n_jobs=-1, refit=True)
        if groups_train is None:
            search.fit(x_train, y_train)
        else:
            search.fit(x_train, y_train, groups=groups_train)
        pipeline = search.best_estimator_
        predicted = pipeline.predict(x_test)
        probabilities = pipeline.predict_proba(x_test)[:, 1] if hasattr(pipeline, "predict_proba") else None
        matrix = sk["confusion_matrix"](y_test, predicted, labels=sorted(set(target)))
        tn, fp, fn, tp = matrix.ravel() if matrix.size == 4 else (0, 0, 0, 0)
        result = {
            "cv_balanced_accuracy_mean": float(np.mean(cv_values)),
            "accuracy": float(sk["accuracy_score"](y_test, predicted)),
            "precision": float(sk["precision_score"](y_test, predicted, zero_division=0)),
            "recall_sensitivity": float(sk["recall_score"](y_test, predicted, zero_division=0)),
            "specificity": float(tn / (tn + fp)) if tn + fp else None,
            "f1": float(sk["f1_score"](y_test, predicted, zero_division=0)),
            "roc_auc": float(sk["roc_auc_score"](y_test, probabilities)) if probabilities is not None else None,
            "brier_loss": float(sk["brier_score_loss"](y_test, probabilities)) if probabilities is not None else None,
            "calibration_metric": "Brier score (lower is better); no calibration curve is generated by this scaffold",
            "best_parameters": search.best_params_,
            "confusion_matrix": matrix.tolist(),
            "class_counts": {str(key): int(value) for key, value in pd.Series(y_train).value_counts().items()},
        }
        outputs[name] = {"metrics": result, "pipeline": pipeline}
    if output_dir:
        target_dir = Path(output_dir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            import joblib
        except ImportError as exc:
            raise RuntimeError("Install joblib from requirements-ml.txt to save model artifacts.") from exc
        metrics = {}
        for name, value in outputs.items():
            joblib.dump(value["pipeline"], target_dir / f"{task_key}_{name.lower()}.joblib")
            metrics[name] = value["metrics"]
        (target_dir / f"{task_key}_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return outputs


def model_status() -> dict[str, str]:
    return {key: spec.status for key, spec in TASKS.items()}
