"""Chest X-ray research scaffolding; labels are weak and outputs are not diagnoses."""
from pathlib import Path


ARCHITECTURES = ("CNN", "ResNet", "DenseNet", "EfficientNet")


def inspect_image(path: str | Path) -> dict:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required for image validation.") from exc
    image_path = Path(path)
    if not image_path.is_file() or image_path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError("Provide an existing PNG or JPEG image.")
    with Image.open(image_path) as image:
        image.verify()
    with Image.open(image_path) as image:
        return {"width": image.width, "height": image.height, "mode": image.mode,
                "format": image.format, "multi_label": True}


def build_backbone(name: str, label_count: int = 14):
    if label_count < 1:
        raise ValueError("At least one output label is required.")
    try:
        from torch import nn
        from torchvision import models
    except ImportError as exc:
        raise RuntimeError("Install optional Torch dependencies from requirements-ml.txt.") from exc
    normalized = name.lower()
    if normalized == "cnn":
        return nn.Sequential(nn.Conv2d(3, 32, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
                             nn.Conv2d(32, 64, 3, padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d(1),
                             nn.Flatten(), nn.Linear(64, label_count))
    if normalized == "resnet":
        model = models.resnet18(weights=None)
        model.fc = nn.Linear(model.fc.in_features, label_count)
        return model
    if normalized == "densenet":
        model = models.densenet121(weights=None)
        model.classifier = nn.Linear(model.classifier.in_features, label_count)
        return model
    if normalized == "efficientnet":
        model = models.efficientnet_b0(weights=None)
        model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, label_count)
        return model
    raise ValueError("Architecture must be CNN, ResNet, DenseNet, or EfficientNet.")


def image_preprocessing_plan() -> tuple[str, ...]:
    return ("validate image decode and dimensions", "convert to RGB", "resize/crop to fixed shape",
            "normalize using training-set statistics or documented pretrained weights",
            "fit augmentations on training partition only", "split by patient before augmentation")
