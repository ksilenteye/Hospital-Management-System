"""Lazy, artifact-backed diagnostic inference adapters.

No training or prediction is performed at import/startup. Artifacts must be
provided separately and explicitly activated after their schema is checked.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from hms.errors import ValidationError


DIABETES_COLUMNS = (
    "age", "bmi", "HbA1c_level", "blood_glucose_level",
    "hypertension", "heart_disease", "gender", "smoking_history",
)


def artifact_path(model) -> Path:
    project_root = Path(__file__).resolve().parents[2]
    configured_root = os.getenv("HMS_MODEL_DIR")
    if configured_root:
        base = Path(configured_root).expanduser().resolve()
        candidate = (base / Path(model.artifact_path).name).resolve()
        if candidate != base and base not in candidate.parents:
            raise ValidationError("Configured model artifact path is outside the model directory.")
        return candidate
    base = project_root.resolve()
    candidate = (base / model.artifact_path).resolve()
    if base not in candidate.parents:
        raise ValidationError("Registered model artifact path is outside the project.")
    return candidate


def model_artifact_status(model) -> tuple[bool, str]:
    if not model.active:
        return False, model.availability_note or "Model is not activated."
    path = artifact_path(model)
    if not path.is_file():
        return False, f"Model artifact is missing: {path.name}"
    return True, "Artifact is configured."


def validate_diabetes_features(features: dict[str, Any]) -> dict[str, Any]:
    if set(features) != set(DIABETES_COLUMNS):
        missing = sorted(set(DIABETES_COLUMNS) - set(features))
        extra = sorted(set(features) - set(DIABETES_COLUMNS))
        detail = []
        if missing:
            detail.append("missing: " + ", ".join(missing))
        if extra:
            detail.append("unsupported: " + ", ".join(extra))
        raise ValidationError("Diabetes input schema mismatch (" + "; ".join(detail) + ").")
    cleaned: dict[str, Any] = {}
    for key in DIABETES_COLUMNS:
        value = features[key]
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValidationError(f"Required diabetes feature {key} is missing.")
        if key in {"gender", "smoking_history"}:
            if not isinstance(value, str):
                raise ValidationError(f"{key} must be a category from the training notebook.")
            value = value.strip()
        else:
            if isinstance(value, bool):
                value = int(value)
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise ValidationError(f"{key} must be numeric.") from exc
            if not np.isfinite(value):
                raise ValidationError(f"{key} must be finite.")
            if key in {"hypertension", "heart_disease"} and value not in {0.0, 1.0}:
                raise ValidationError(f"{key} must be 0 or 1.")
            if key in {"age", "bmi", "HbA1c_level", "blood_glucose_level"} and value <= 0:
                raise ValidationError(f"{key} must be greater than zero.")
            if value.is_integer() and key in {"age", "hypertension", "heart_disease"}:
                value = int(value)
        cleaned[key] = value
    if cleaned["gender"] not in {"Female", "Male"}:
        raise ValidationError("The supplied training notebook supports only Female and Male gender categories.")
    if cleaned["smoking_history"] not in {"current", "non-smoker", "past_smoker"}:
        raise ValidationError("Smoking history must match the notebook categories: current, non-smoker, past_smoker.")
    return cleaned


def preprocess_image(image_bytes: bytes, model_key: str) -> np.ndarray:
    try:
        with Image.open(__import__("io").BytesIO(image_bytes)) as source:
            source.verify()
        with Image.open(__import__("io").BytesIO(image_bytes)) as source:
            image = source.convert("RGB").resize(
                (256, 256) if model_key == "lung_mobilenet" else (224, 224),
                resample=Image.Resampling.NEAREST,
            )
            arr = np.asarray(image, dtype=np.float32)
    except Exception as exc:
        raise ValidationError("The diagnostic image is corrupt or cannot be decoded.") from exc
    if arr.ndim != 3 or arr.shape[2] != 3 or not arr.size:
        raise ValidationError("The diagnostic image must decode as a non-empty RGB image.")
    if model_key == "lung_mobilenet":
        # Notebook enhance_image: addWeighted(image,1.5,image,-0.5) is identity,
        # then apply the supplied 3x3 sharpen kernel and brighten channel index 2.
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        padded = np.pad(arr, ((1, 1), (1, 1), (0, 0)), mode="reflect")
        sharpened = np.zeros_like(arr)
        for row in range(3):
            for col in range(3):
                weight = kernel[row, col]
                if weight:
                    sharpened += weight * padded[row:row + arr.shape[0], col:col + arr.shape[1], :]
        arr = np.clip(sharpened, 0, 255)
        arr[:, :, 2] = np.clip(arr[:, :, 2] * 1.25, 0, 255)
    return np.expand_dims(arr / 255.0, axis=0)


def load_model(model):
    path = artifact_path(model)
    if not model.active or not path.is_file():
        raise ValidationError("This model is unavailable because its activated trained artifact is missing.")
    suffix = path.suffix.lower()
    try:
        if model.input_type == "tabular":
            if suffix not in {".joblib", ".pkl"}:
                raise ValidationError("Diabetes model artifact must be a joblib/pickle pipeline.")
            import joblib
            loaded = joblib.load(path)
            classes = getattr(loaded, "classes_", None)
            if classes is None and hasattr(loaded, "best_estimator_"):
                classes = getattr(loaded.best_estimator_, "classes_", None)
            if classes is None or len(classes) != len(model.class_labels):
                raise ValidationError("Diabetes artifact class count does not match the registry.")
            pipeline = loaded.best_estimator_ if hasattr(loaded, "best_estimator_") else loaded
            preprocessor = getattr(pipeline, "named_steps", {}).get("preprocessor")
            feature_names = getattr(preprocessor, "feature_names_in_", None)
            if feature_names is None or set(feature_names) != set(DIABETES_COLUMNS):
                raise ValidationError("Diabetes artifact input columns do not match the supplied notebook schema.")
            return loaded
        if suffix not in {".keras", ".h5", ".hdf5"}:
            raise ValidationError("Image model artifact must be a Keras .keras/.h5/.hdf5 model.")
        from tensorflow import keras
        loaded = keras.models.load_model(path, compile=False)
        output_count = int(loaded.output_shape[-1])
        if output_count != len(model.class_labels) or not model.class_labels:
            raise ValidationError("Image model output class count does not match verified registry labels.")
        expected_size = 256 if model.model_key == "lung_mobilenet" else 224
        input_shape = loaded.input_shape
        if isinstance(input_shape, list) or len(input_shape) != 4 or tuple(input_shape[1:]) != (expected_size, expected_size, 3):
            raise ValidationError("Image artifact input shape does not match its registered preprocessing.")
        return loaded
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(f"Model loading failed ({type(exc).__name__}).") from exc


def _diabetes_feature_contributions(estimator, values: dict[str, Any]) -> tuple[dict | None, dict]:
    pipeline = estimator.best_estimator_ if hasattr(estimator, "best_estimator_") else estimator
    try:
        import pandas as pd
        frame = pd.DataFrame([{name: values[name] for name in DIABETES_COLUMNS}])
        preprocessor = pipeline.named_steps["preprocessor"]
        classifier = pipeline.named_steps["classifier"]
        transformed = preprocessor.transform(frame)
        names = list(preprocessor.get_feature_names_out())
        try:
            import shap
            explanation = shap.TreeExplainer(classifier)(transformed)
            vals = explanation.values
            if vals.ndim == 3:
                vals = vals[0, :, 1]
            elif vals.ndim == 2:
                vals = vals[0]
            contributions = {name: float(value) for name, value in zip(names, vals)}
            return contributions, {"method": "SHAP TreeExplainer", "scope": "local", "causal": False}
        except ImportError:
            importance = getattr(classifier, "feature_importances_", None)
            if importance is not None:
                return ({name: float(value) for name, value in zip(names, importance)},
                        {"method": "Random Forest impurity importance", "scope": "global, not patient-specific", "causal": False})
            return None, {"method": "unavailable", "scope": "none", "causal": False}
    except Exception as exc:
        return None, {"method": "unavailable", "scope": "none", "causal": False,
                      "reason": type(exc).__name__}


def gradcam_overlay(model, tensor: np.ndarray) -> bytes | None:
    """Create an optional Grad-CAM overlay; failure never suppresses the model output."""
    try:
        import tensorflow as tf
        from tensorflow import keras
        conv_layer = None
        for outer in reversed(model.layers):
            layers = reversed(outer.layers) if isinstance(outer, keras.Model) else [outer]
            for layer in layers:
                shape = getattr(getattr(layer, "output", None), "shape", None)
                if shape is not None and len(shape) == 4:
                    conv_layer = layer
                    break
            if conv_layer is not None:
                break
        if conv_layer is None:
            return None
        grad_model = keras.Model(model.inputs, [conv_layer.output, model.output])
        input_tensor = tf.convert_to_tensor(tensor, dtype=tf.float32)
        with tf.GradientTape() as tape:
            conv_outputs, predictions = grad_model(input_tensor, training=False)
            class_index = tf.argmax(predictions[0])
            score = predictions[:, class_index]
        gradients = tape.gradient(score, conv_outputs)
        if gradients is None:
            return None
        weights = tf.reduce_mean(gradients, axis=(1, 2), keepdims=True)
        heat = tf.reduce_sum(weights * conv_outputs, axis=-1)[0]
        heat = tf.maximum(heat, 0)
        maximum = tf.reduce_max(heat)
        if float(maximum.numpy()) <= 0:
            return None
        heat = heat / maximum
        heat = tf.image.resize(heat[..., None], (tensor.shape[1], tensor.shape[2])).numpy()[..., 0]
        intensity = np.clip(heat, 0, 1)
        original = np.clip(tensor[0] * 255, 0, 255).astype(np.float32)
        colors = np.stack([
            np.clip(intensity * 255, 0, 255),
            np.clip((1 - np.abs(intensity - 0.5) * 2) * 220, 0, 255),
            np.clip((1 - intensity) * 255, 0, 255),
        ], axis=-1)
        alpha = (0.15 + 0.35 * intensity)[..., None]
        overlay = np.clip(original * (1 - alpha) + colors * alpha, 0, 255).astype(np.uint8)
        output = __import__("io").BytesIO()
        Image.fromarray(overlay, mode="RGB").save(output, format="PNG")
        return output.getvalue()
    except Exception:
        return None


def predict(model, *, image_bytes: bytes | None = None,
            diabetes_features: dict[str, Any] | None = None) -> dict[str, Any]:
    estimator = load_model(model)
    if model.input_type == "image":
        if not image_bytes:
            raise ValidationError("The diagnostic image is missing.")
        tensor = preprocess_image(image_bytes, model.model_key)
        raw = np.asarray(estimator.predict(tensor, verbose=0)).reshape(-1)
        labels = model.class_labels
        if raw.size != len(labels) or not np.isfinite(raw).all():
            raise ValidationError("Model returned an invalid class-score vector.")
        if (raw < 0).any() or raw.sum() <= 0:
            raise ValidationError("Model returned invalid class probabilities.")
        index = int(np.argmax(raw))
        scores = {labels[i]: float(raw[i]) for i in range(len(labels))}
        heatmap = gradcam_overlay(estimator, tensor)
        return {
            "predicted_class": labels[index], "score": float(raw[index]), "class_scores": scores,
            "feature_contributions": None,
            "explanation_metadata": {"method": "model-output summary", "scope": "output only",
                                     "causal": False, "image_explanation": (
                                         "Grad-CAM activation overlay generated." if heatmap else
                                         "Grad-CAM could not be produced for this artifact; model output is unchanged.")},
            "model_output_metadata": {"input_shape": list(tensor.shape[1:]), "preprocessing": model.preprocessing_version},
            "heatmap_png": heatmap,
        }

    values = validate_diabetes_features(diabetes_features or {})
    import pandas as pd
    frame = pd.DataFrame([{name: values[name] for name in DIABETES_COLUMNS}])
    raw_class = estimator.predict(frame)[0]
    classes = list(getattr(estimator, "classes_", []))
    if not classes and hasattr(estimator, "best_estimator_"):
        classes = list(getattr(estimator.best_estimator_, "classes_", []))
    scores = None
    score = None
    if hasattr(estimator, "predict_proba"):
        probabilities = np.asarray(estimator.predict_proba(frame)).reshape(-1)
        if classes and len(classes) == len(probabilities):
            scores = {str(label): float(prob) for label, prob in zip(classes, probabilities)}
            score = float(probabilities[list(classes).index(raw_class)])
    contributions, attribution = _diabetes_feature_contributions(estimator, values)
    return {
        "predicted_class": str(raw_class), "score": score, "class_scores": scores,
        "feature_contributions": contributions,
        "explanation_metadata": {"method": "bounded output explanation", "attribution": attribution,
                                 "causal": False},
        "model_output_metadata": {"input_features": values, "preprocessing": model.preprocessing_version},
    }


def explain_prediction(model, prediction: dict[str, Any]) -> str:
    label = prediction["predicted_class"]
    score = prediction.get("score")
    score_text = f" The model score for this class is {score:.3f}." if score is not None else ""
    if prediction.get("feature_contributions"):
        ranked = sorted(prediction["feature_contributions"].items(),
                        key=lambda item: abs(item[1]), reverse=True)[:4]
        items = ", ".join(f"{name} ({value:+.3f})" for name, value in ranked)
        attribution = prediction.get("explanation_metadata", {}).get("attribution", {})
        prefix = "Patient-specific feature contributions" if attribution.get("scope") == "local" else "Global model importance (not patient-specific)"
        detail = f" {prefix}: {items}. Feature association is not causation."
    else:
        detail = " No patient-specific feature attribution is available."
    return (f"Model {model.name} ({model.version}) returned class “{label}”.{score_text}"
            f"{detail} This is an unvalidated decision-support output, not a confirmed diagnosis. "
            "The model does not determine treatment.")
