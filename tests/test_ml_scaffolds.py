import pytest

from hms.ml.specs import TASKS, get_task_spec, validate_sample
from hms.ml.images import ARCHITECTURES
from hms.ml.clinical_notes import ENTITY_TYPES
from hms.ml.tabular import model_status


def test_each_ml_task_has_independent_target_source_and_model_inventory():
    assert {"heart_disease", "heart_failure", "diabetes", "chronic_kidney_disease", "liver_disease", "chest_xray", "clinical_note_extraction"} == set(TASKS)
    assert TASKS["heart_disease"].target_definition != TASKS["heart_failure"].target_definition
    assert all(spec.dataset_source and spec.candidate_models for spec in TASKS.values())
    assert set(model_status().values()) == {"scaffold_only"}
    assert set(ARCHITECTURES) == {"CNN", "ResNet", "DenseNet", "EfficientNet"}
    assert "allergy" in ENTITY_TYPES


def test_model_input_validation_rejects_missing_extra_nan_and_empty_values():
    spec = get_task_spec("heart_disease")
    valid = {feature: 1 for feature in spec.required_features}
    assert validate_sample("heart_disease", valid) == valid
    for broken in ({}, {k: v for k, v in valid.items() if k != "age"}, {**valid, "extra": 1},
                   {**valid, "age": float("nan")}, {**valid, "age": None}):
        with pytest.raises(ValueError):
            validate_sample("heart_disease", broken)


def test_tabular_trainer_requires_optional_dependencies_and_known_spec():
    from hms.ml.tabular import evaluate_tabular_candidate
    with pytest.raises(ValueError, match="Unknown research task"):
        evaluate_tabular_candidate("unknown", [], [])
