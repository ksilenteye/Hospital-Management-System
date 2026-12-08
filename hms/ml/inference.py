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


DIABETES_THRESHOLDS = {
    "diabetes_hist_gradient_boosting_default": 0.5,
    "diabetes_f2_optimized": 0.15713579648691908,
}


def _diabetes_pipeline(loaded):
    return loaded["pipeline"] if isinstance(loaded, dict) and "pipeline" in loaded else loaded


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
    if cleaned["gender"] not in {"Female", "Male", "Other"}:
        raise ValidationError("Gender must match a training category: Female, Male, or Other.")
    smoking_aliases = {"Not recorded": "No Info", "non-smoker": "never", "past_smoker": "former"}
    cleaned["smoking_history"] = smoking_aliases.get(cleaned["smoking_history"], cleaned["smoking_history"])
    if cleaned["smoking_history"] not in {"No Info", "current", "ever", "former", "never", "not current"}:
        raise ValidationError("Smoking history must match a training category: No Info, current, ever, former, never, or not current.")
    return cleaned


def preprocess_image(image_bytes: bytes, model_key: str) -> np.ndarray:
    if model_key == "brain_tumor_effnetb0":
        ok, message = assess_brain_mri_image(image_bytes)
        if not ok:
            raise ValidationError(message)
    elif model_key in {"lung_resnet50", "lung_efficientnetv2_l"}:
        ok, message = assess_lung_xray_image(image_bytes)
        if not ok:
            raise ValidationError(message)
    try:
        with Image.open(__import__("io").BytesIO(image_bytes)) as source:
            source.verify()
        with Image.open(__import__("io").BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
            if model_key == "brain_tumor_effnetb0":
                # Training notebook used OpenCV BGR images and unscaled 0..255 values.
                image = image.resize((150, 150), resample=Image.Resampling.BILINEAR)
                arr = np.asarray(image, dtype=np.float32)[:, :, ::-1].copy()
            else:
                size = {"lung_mobilenet": 256, "lung_resnet50": 320,
                        "lung_efficientnetv2_l": 320}.get(model_key, 224)
                image = image.resize((size, size), resample=Image.Resampling.BILINEAR)
                arr = np.asarray(image, dtype=np.float32)
    except Exception as exc:
        raise ValidationError("The diagnostic image is corrupt or cannot be decoded.") from exc
    if arr.ndim != 3 or arr.shape[2] != 3 or not arr.size:
        raise ValidationError("The diagnostic image must decode as a non-empty RGB image.")
    if model_key in {"lung_resnet50", "lung_efficientnetv2_l"}:
        mean = np.array([0.49495694] * 3, dtype=np.float32)
        std = np.array([0.24466455] * 3, dtype=np.float32)
        arr = (arr / 255.0 - mean) / std
    elif model_key == "lung_mobilenet":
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
    if model_key == "brain_tumor_effnetb0":
        return np.expand_dims(arr, axis=0)
    return np.expand_dims(arr / 255.0, axis=0)


def assess_brain_mri_image(image_bytes: bytes) -> tuple[bool, str]:
    """Conservative format/content sanity screen, not a trained modality detector.

    The brain model was trained on square, mostly grayscale MRI slices with dark
    scan backgrounds. Obvious color photographs, non-square uploads, and images
    without a dark scan border are held for replacement. This cannot prove that
    an image is an MRI or reliably catch every out-of-domain image.
    """
    try:
        with Image.open(__import__("io").BytesIO(image_bytes)) as src:
            image_format = src.format
            src.verify()
        with Image.open(__import__("io").BytesIO(image_bytes)) as src:
            rgb = np.asarray(src.convert("RGB").resize((160, 160), Image.Resampling.BILINEAR), dtype=np.float32)
    except Exception:
        return False, "This file is not a readable image. Upload a brain MRI image as PNG or JPEG."
    if len(image_bytes) > 15 * 1024 * 1024:
        return False, "Image is too large for the brain MRI analyzer. Upload a smaller PNG or JPEG image."
    if image_format not in {"PNG", "JPEG"}:
        return False, "Unsupported image format. For this brain MRI analyzer, upload a PNG or JPEG scan image."
    aspect = rgb.shape[1] / max(1, rgb.shape[0])
    if not 0.70 <= aspect <= 1.43:
        return False, "This image shape does not match the square brain MRI slices expected by this analyzer. Upload a brain MRI slice, not a photo or document."
    channel_spread = np.mean(np.max(rgb, axis=2) - np.min(rgb, axis=2))
    if channel_spread > 24:
        return False, "This looks like a color photograph rather than the grayscale brain MRI images expected by this analyzer. Upload a brain MRI scan image."
    gray = rgb.mean(axis=2)
    h, w = gray.shape
    corner = np.concatenate([gray[:24, :24].ravel(), gray[:24, -24:].ravel(),
                             gray[-24:, :24].ravel(), gray[-24:, -24:].ravel()])
    center = gray[h//4:3*h//4, w//4:3*w//4]
    dark_corner_fraction = float(np.mean(corner < 45))
    if dark_corner_fraction < 0.35 or float(np.median(corner)) >= float(np.median(center)) * 0.85:
        return False, "The image does not show the dark scan background expected for this brain MRI model. Check that you selected an MRI slice, not another body image or a screenshot."
    return True, "Image passed the basic brain MRI format screen. This screen is not a reliable modality classifier; verify the scan before proceeding."


def assess_lung_xray_image(image_bytes: bytes) -> tuple[bool, str]:
    """Conservative chest X-ray sanity screen; not a trained modality detector."""
    try:
        with Image.open(__import__("io").BytesIO(image_bytes)) as src:
            image_format = src.format
            src.verify()
        with Image.open(__import__("io").BytesIO(image_bytes)) as src:
            rgb = np.asarray(src.convert("RGB").resize((160, 160), Image.Resampling.BILINEAR), dtype=np.float32)
    except Exception:
        return False, "This file is not a readable image. Upload a chest X-ray as PNG or JPEG."
    if image_format not in {"PNG", "JPEG"}:
        return False, "Unsupported image format. For the lung X-ray analyzer, upload a PNG or JPEG image."
    if len(image_bytes) > 15 * 1024 * 1024:
        return False, "Image is too large for the lung X-ray analyzer. Upload a smaller PNG or JPEG image."
    aspect = rgb.shape[1] / max(1, rgb.shape[0])
    if not 0.55 <= aspect <= 1.50:
        return False, "This image shape does not match the chest X-rays expected by the analyzer. Upload a chest X-ray, not a photo or document."
    channel_spread = float(np.mean(np.max(rgb, axis=2) - np.min(rgb, axis=2)))
    if channel_spread > 30:
        return False, "This appears to be a color photograph rather than a grayscale chest X-ray. Upload a chest X-ray image."
    gray = rgb.mean(axis=2)
    if float(np.std(gray)) < 18 or float(np.percentile(gray, 95) - np.percentile(gray, 5)) < 45:
        return False, "This image has too little X-ray-like grayscale contrast. Check that you selected a chest X-ray, not a blank image or unrelated picture."
    return True, "Image passed the basic chest X-ray format screen. This screen is not a reliable modality classifier; verify the scan before proceeding."


def _build_torch_model(model_key: str):
    try:
        import torch.nn as nn
        from torchvision.models import resnet50
    except ImportError as exc:
        raise ValidationError("Install the optional PyTorch and torchvision packages to load this image model.") from exc
    if model_key == "lung_resnet50":
        model = resnet50(weights=None)
        model.fc = nn.Linear(model.fc.in_features, 5)
        return model
    if model_key == "lung_efficientnetv2_l":
        try:
            import timm
        except ImportError as exc:
            raise ValidationError("Install the optional timm package to load EfficientNetV2-L.") from exc
        # The exported comparison checkpoint uses timm's stock classifier head,
        # not the separate custom-head notebook architecture.
        return timm.create_model(
            "tf_efficientnetv2_l.in21k_ft_in1k", pretrained=False, num_classes=5
        )
    raise ValidationError("Unknown PyTorch image model key.")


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
            pipeline = _diabetes_pipeline(loaded)
            if hasattr(pipeline, "best_estimator_"):
                pipeline = pipeline.best_estimator_
            steps = getattr(pipeline, "named_steps", {})
            classifier = steps.get("model") or steps.get("classifier")
            classes = getattr(pipeline, "classes_", None)
            if classes is None:
                classes = getattr(classifier, "classes_", None)
            if classes is None or len(classes) != len(model.class_labels):
                raise ValidationError("Diabetes artifact class count does not match the registry.")
            preprocessor = steps.get("preprocess") or steps.get("preprocessor")
            feature_names = getattr(preprocessor, "feature_names_in_", None)
            if feature_names is None or set(feature_names) != set(DIABETES_COLUMNS):
                raise ValidationError("Diabetes artifact input columns do not match the supplied notebook schema.")
            return loaded
        if suffix == ".pt":
            import torch
            loaded = _build_torch_model(model.model_key)
            try:
                checkpoint = torch.load(path, map_location="cpu", weights_only=True)
            except TypeError:
                checkpoint = torch.load(path, map_location="cpu")
            if isinstance(checkpoint, dict):
                expected_name = {"lung_resnet50": "resnet50", "lung_efficientnetv2_l": "efficientnetv2_l"}.get(model.model_key)
                checkpoint_name = checkpoint.get("name")
                if checkpoint_name and checkpoint_name != expected_name:
                    raise ValidationError("Image checkpoint model name does not match its registry key.")
                checkpoint_classes = checkpoint.get("classes")
                if checkpoint_classes and list(checkpoint_classes) != list(model.class_labels):
                    raise ValidationError("Image checkpoint class order does not match its registered labels.")
                state = checkpoint.get("model", checkpoint)
            else:
                state = checkpoint
            loaded.load_state_dict(state, strict=True)
            loaded.eval()
            return loaded
        if suffix not in {".keras", ".h5", ".hdf5"}:
            raise ValidationError("Image model artifact must be a Keras .keras/.h5/.hdf5 model.")
        from tensorflow import keras
        loaded = keras.models.load_model(path, compile=False)
        output_count = int(loaded.output_shape[-1])
        if output_count != len(model.class_labels) or not model.class_labels:
            raise ValidationError("Image model output class count does not match verified registry labels.")
        expected_size = {"lung_mobilenet": 256, "brain_tumor_effnetb0": 150,
                         "lung_efficientnetv2_l": 320}.get(model.model_key, 224)
        input_shape = loaded.input_shape
        if isinstance(input_shape, list) or len(input_shape) != 4 or tuple(input_shape[1:]) != (expected_size, expected_size, 3):
            raise ValidationError("Image artifact input shape does not match its registered preprocessing.")
        return loaded
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(f"Model loading failed ({type(exc).__name__}).") from exc


def _diabetes_feature_contributions(estimator, values: dict[str, Any]) -> tuple[dict | None, dict]:
    pipeline = _diabetes_pipeline(estimator)
    pipeline = pipeline.best_estimator_ if hasattr(pipeline, "best_estimator_") else pipeline
    try:
        import pandas as pd
        frame = pd.DataFrame([{name: values[name] for name in DIABETES_COLUMNS}])
        steps = pipeline.named_steps
        preprocessor = steps.get("preprocess") or steps.get("preprocessor")
        classifier = steps.get("model") or steps.get("classifier")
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
        if model.model_key in {"lung_resnet50", "lung_efficientnetv2_l"}:
            import torch
            with torch.no_grad():
                logits = estimator(torch.from_numpy(tensor).permute(0, 3, 1, 2).float())
                raw = torch.softmax(logits, dim=1).cpu().numpy().reshape(-1)
            heatmap = None
        else:
            raw = np.asarray(estimator.predict(tensor, verbose=0)).reshape(-1)
            heatmap = gradcam_overlay(estimator, tensor)
        labels = model.class_labels
        if raw.size != len(labels) or not np.isfinite(raw).all():
            raise ValidationError("Model returned an invalid class-score vector.")
        if (raw < 0).any() or raw.sum() <= 0:
            raise ValidationError("Model returned invalid class probabilities.")
        index = int(np.argmax(raw))
        scores = {labels[i]: float(raw[i]) for i in range(len(labels))}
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
    pipeline = _diabetes_pipeline(estimator)
    if hasattr(pipeline, "best_estimator_"):
        pipeline = pipeline.best_estimator_
    classes = list(getattr(pipeline, "classes_", []))
    if not classes:
        steps = getattr(pipeline, "named_steps", {})
        classifier = steps.get("model") or steps.get("classifier")
        classes = list(getattr(classifier, "classes_", []))
    if not hasattr(pipeline, "predict_proba"):
        raise ValidationError("Diabetes model artifact must provide class probabilities for its registered threshold.")
    probabilities = np.asarray(pipeline.predict_proba(frame)).reshape(-1)
    if not classes or len(classes) != len(probabilities):
        raise ValidationError("Diabetes model returned an invalid probability schema.")
    scores = {str(label): float(prob) for label, prob in zip(classes, probabilities)}
    positive_index = list(classes).index(1) if 1 in classes else list(classes).index("1")
    score = float(probabilities[positive_index])
    threshold = DIABETES_THRESHOLDS.get(model.model_key, 0.5)
    raw_class = 1 if score >= threshold else 0
    contributions, attribution = _diabetes_feature_contributions(estimator, values)
    return {
        "predicted_class": "Dataset class 1 flag" if raw_class == 1 else "Dataset class 0 flag",
        "score": score, "class_scores": scores,
        "feature_contributions": contributions,
        "explanation_metadata": {"method": "bounded output explanation", "attribution": attribution,
                                 "causal": False},
        "model_output_metadata": {"input_features": values, "preprocessing": model.preprocessing_version,
                                  "decision_threshold": threshold,
                                  "threshold_policy": "research operating point; not a diagnosis"},
    }


def explain_prediction(model, prediction: dict[str, Any]) -> str:
    label = prediction["predicted_class"]
    score = prediction.get("score")
    if score is not None and model.input_type == "tabular":
        threshold = prediction.get("model_output_metadata", {}).get("decision_threshold", 0.5)
        score_text = f" Dataset class 1 probability is {score:.3f}; this model uses threshold {threshold:.3f}."
    else:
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
