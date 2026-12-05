"""Local-only clinical note NLP adapter hooks; no model is downloaded or invoked by HMS."""


ENTITY_TYPES = (
    "symptom", "duration", "severity", "medical_history", "medication",
    "allergy", "examination", "follow_up", "nursing_task_suggestion",
)
PIPELINE_STAGES = ("consented audio capture", "ASR", "tokenization", "clinical NER",
                   "sequence labeling", "doctor review", "explicit field approval")


def load_local_tokenizer(model_directory: str):
    try:
        from transformers import AutoTokenizer
    except ImportError as exc:
        raise RuntimeError("Install optional Transformers dependencies from requirements-ml.txt.") from exc
    if not model_directory:
        raise ValueError("Specify an already-approved local model directory.")
    return AutoTokenizer.from_pretrained(model_directory, local_files_only=True)
