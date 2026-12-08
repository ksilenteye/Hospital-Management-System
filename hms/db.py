from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from hms.config import Settings, load_settings
from hms.models import (
    Base, MedicalReport, ObservationType, Patient, ReportAccessGrant, SchemaVersion, Specialization,
    AIModelRegistry,
)
from hms.audit import log_audit

CURRENT_SCHEMA_VERSION = 16

DEFAULT_SPECIALIZATIONS = [
    ("cardiology", "Cardiology"),
    ("general_medicine", "General Medicine"),
    ("ophthalmology", "Ophthalmology"),
    ("endocrinology", "Endocrinology"),
    ("pediatrics", "Pediatrics"),
    ("orthopedics", "Orthopedics"),
]

DEFAULT_OBSERVATION_TYPES = [
    ("blood_pressure", "Blood pressure", "vitals", "composite", "mmHg"),
    ("glucose", "Blood glucose", "labs", "numeric", "mg/dL"),
    ("hba1c", "HbA1c", "labs", "numeric", "%"),
    ("height", "Height", "vitals", "numeric", "cm"),
    ("weight", "Weight", "vitals", "numeric", "kg"),
    ("temperature", "Temperature", "vitals", "numeric", "C"),
    ("spo2", "Oxygen saturation", "vitals", "numeric", "%"),
    ("heart_rate", "Heart rate", "vitals", "numeric", "bpm"),
    ("respiratory_rate", "Respiratory rate", "vitals", "numeric", "breaths/min"),
    ("eye_prescription", "Eye prescription", "eye", "composite", None),
    ("lab_result", "Laboratory result", "labs", "text", None),
]


def _ensure_sqlite_parent(url: str) -> None:
    if url.startswith("sqlite:///"):
        raw = url.replace("sqlite:///", "", 1)
        if raw not in {":memory:", ""} and not raw.startswith("file:"):
            Path(raw).parent.mkdir(parents=True, exist_ok=True)


def create_engine_from_settings(settings: Settings | None = None) -> Engine:
    settings = settings or load_settings()
    _ensure_sqlite_parent(settings.database_url)
    connect_args = {}
    if settings.database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(settings.database_url, future=True, connect_args=connect_args)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):  # noqa: ANN001
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def seed_reference_data(session: Session) -> None:
    for code, name in DEFAULT_SPECIALIZATIONS:
        if session.scalar(select(Specialization).where(Specialization.code == code)) is None:
            session.add(Specialization(code=code, name=name))
    for code, name, category, kind, unit in DEFAULT_OBSERVATION_TYPES:
        if session.scalar(select(ObservationType).where(ObservationType.code == code)) is None:
            session.add(
                ObservationType(
                    code=code, name=name, category=category, value_kind=kind, default_unit=unit
                )
            )
    model_rows = [
        ("diabetes_random_forest", "Diabetes Prediction (legacy placeholder)", "not-exported", "RandomForestClassifier pipeline",
         "tabular", ["laboratory"], ["0", "1"],
         "diabetes-notebook-pipeline-v1:scaled-numeric-onehot-gender-smoking-resampled",
         "models/diabetes_random_forest.joblib",
         "Legacy Mark3 registry compatibility entry. No trained artifact was supplied; keep inactive."),
        ("brain_tumor_effnetb0", "Brain MRI Tumor Classifier (experimental)", "not-verified", "EfficientNetB0",
         "image", ["imaging"], ["glioma_tumor", "no_tumor", "meningioma_tumor", "pituitary_tumor"],
         "opencv-bgr-150x150-raw255-v1", "ML-model/brain/braintumor.keras",
         "Notebook split the combined original training and testing folders after combining them. Its held-out evaluation is therefore not independent; experimental demonstration only."),
        ("lung_resnet50", "Lung X-ray ResNet50", "not-verified", "torchvision ResNet50, 5-class comparison checkpoint",
         "image", ["imaging"], ["Bacterial Pneumonia", "Corona Virus Disease", "Normal", "Tuberculosis", "Viral Pneumonia"],
         "rgb-320-dataset-mean-std-v1", "ML-model/Lung/resnet50_best.pt",
         "Trained checkpoint from the comparison notebook. Dataset-level exact-duplicate audit only; transformed duplicates and patient overlap are not excluded."),
        ("lung_efficientnetv2_l", "Lung X-ray EfficientNetV2-L", "not-verified", "timm tf_efficientnetv2_l.in21k_ft_in1k, stock 5-class head",
         "image", ["imaging"], ["Bacterial Pneumonia", "Corona Virus Disease", "Normal", "Tuberculosis", "Viral Pneumonia"],
         "rgb-320-dataset-mean-std-v1", "ML-model/Lung/efficientnetv2_l_best.pt",
         "Trained checkpoint from the comparison notebook. Dataset-level exact-duplicate audit only; transformed duplicates and patient overlap are not excluded."),
        ("diabetes_hist_gradient_boosting_default", "Diabetes Classifier (default 0.50 threshold)", "not-verified", "HistGradientBoosting pipeline",
         "tabular", ["laboratory"], ["0", "1"],
         "diabetes-100k-preprocess-v1:threshold-0.50", "ML-model/diabitic/default_threshold_all_features.joblib",
         "Model reproduces labels in the supplied public dataset; HbA1c and glucose may be label-proximal. Research only."),
        ("diabetes_f2_optimized", "Diabetes Classifier (F2 threshold 0.157136)", "not-verified", "HistGradientBoosting pipeline",
         "tabular", ["laboratory"], ["0", "1"],
         "diabetes-100k-preprocess-v1:threshold-0.157136", "ML-model/diabitic/f2_optimized_all_features.joblib",
         "F2 operating point trades precision for recall; reported held-out metrics are exploratory. Research only."),
    ]
    for key, name, version, architecture, input_type, service_types, labels, preprocessing, artifact, note in model_rows:
        existing = session.scalar(select(AIModelRegistry).where(AIModelRegistry.model_key == key))
        if existing is None:
            session.add(AIModelRegistry(
                model_key=key, name=name, version=version, architecture=architecture,
                input_type=input_type, supported_service_types=service_types,
                class_labels=labels, preprocessing_version=preprocessing,
                artifact_path=artifact, active=False, availability_note=note,
            ))
        elif not existing.active:
            existing.name=name; existing.version=version; existing.architecture=architecture
            existing.input_type=input_type; existing.supported_service_types=service_types
            existing.class_labels=labels; existing.preprocessing_version=preprocessing
            existing.artifact_path=artifact; existing.availability_note=note


def _migrate_additive_columns(engine: Engine) -> None:
    columns_to_ensure = [
        ("appointments", "ends_at", "DATETIME"),
        ("appointments", "needs_reschedule", "BOOLEAN DEFAULT 0 NOT NULL"),
        ("appointments", "absence_leave_id", "INTEGER REFERENCES doctor_leaves(id)"),
        ("doctors", "minimum_appointments_per_hour", "INTEGER DEFAULT 1 NOT NULL"),
        ("doctor_workplaces", "department_id", "INTEGER REFERENCES departments(id)"),
        ("doctor_schedules", "appointments_per_hour", "INTEGER DEFAULT 2 NOT NULL"),
        ("doctor_schedule_exceptions", "appointments_per_hour", "INTEGER DEFAULT 2 NOT NULL"),
        ("doctor_leaves", "status", "VARCHAR(24) DEFAULT 'approved' NOT NULL"),
        ("doctor_leaves", "reviewed_by_user_id", "INTEGER REFERENCES users(id)"),
        ("doctor_leaves", "reviewed_at", "DATETIME"),
        ("doctor_leaves", "decision_note", "VARCHAR(255)"),
        ("doctor_schedules", "slot_duration_minutes", "INTEGER DEFAULT 30 NOT NULL"),
        ("appointments", "room_id", "INTEGER REFERENCES facility_rooms(id)"),
        ("diagnostic_slots", "reserved_count", "INTEGER DEFAULT 0 NOT NULL"),
        ("clinical_scribe_sessions", "approved_items", "JSON"),
        ("prescriptions", "sensitivity", "VARCHAR(24) DEFAULT 'standard' NOT NULL"),
        ("diagnostic_results", "sensitivity", "VARCHAR(24) DEFAULT 'standard' NOT NULL"),
        ("diagnostic_bookings", "checked_in_at", "DATETIME"),
        ("diagnostic_bookings", "completed_at", "DATETIME"),
        ("diagnostic_results", "result_type", "VARCHAR(24) DEFAULT 'text' NOT NULL"),
        ("diagnostic_results", "test_date", "DATE"),
        ("diagnostic_results", "image_path", "VARCHAR(500)"),
        ("diagnostic_results", "readings", "JSON"),
        ("diagnostic_results", "uploaded_at", "DATETIME"),
        ("ai_predictions", "heatmap_path", "VARCHAR(500)"),
        ("clinical_reports", "sensitivity", "VARCHAR(24) DEFAULT 'standard' NOT NULL"),
        ("medical_reports", "sensitivity", "VARCHAR(24) DEFAULT 'standard' NOT NULL"),
        ("patient_observations", "sensitivity", "VARCHAR(24) DEFAULT 'standard' NOT NULL"),
        ("nursing_tasks", "category", "VARCHAR(48) DEFAULT 'general_nursing' NOT NULL"),
        ("nursing_tasks", "task_type_id", "INTEGER REFERENCES nursing_task_types(id)"),
        ("nursing_tasks", "ordering_doctor_id", "INTEGER REFERENCES doctors(id)"),
        ("notifications", "entity_type", "VARCHAR(64)"),
        ("notifications", "entity_id", "INTEGER"),
        ("notifications", "dedupe_key", "VARCHAR(180)"),
        ("users", "session_version", "INTEGER DEFAULT 0 NOT NULL"),
        ("patients", "identity_status", "VARCHAR(24) DEFAULT 'pending' NOT NULL"),
        ("patients", "identity_reviewed_by", "INTEGER REFERENCES users(id)"),
        ("patients", "identity_reviewed_at", "DATETIME"),
        ("patients", "identity_review_note", "TEXT"),
        ("doctors", "department", "VARCHAR(120)"),
        ("patient_observations", "is_critical", "BOOLEAN DEFAULT 0"),
        ("patient_observations", "conflict_detected", "BOOLEAN DEFAULT 0"),
        ("patient_observations", "conflict_group_id", "VARCHAR(36)"),
        ("observation_versions", "original_value_numeric", "FLOAT"),
        ("observation_versions", "original_unit", "VARCHAR(32)"),
        ("observation_versions", "conversion_formula", "VARCHAR(64)"),
        ("observation_versions", "reference_range", "VARCHAR(120)"),
        ("correction_requests", "reminder_3d_sent_at", "DATETIME"),
        ("correction_requests", "reminder_7d_sent_at", "DATETIME"),
        ("correction_requests", "escalated_at", "DATETIME"),
        ("medical_reports", "is_canonical", "BOOLEAN DEFAULT 1"),
        ("medical_reports", "canonical_report_id", "INTEGER"),
        ("medical_reports", "duplicate_status", "VARCHAR(32)"),
        ("report_access_grants", "expires_at", "DATETIME"),
        ("emergency_access_grants", "post_review_status", "VARCHAR(32) DEFAULT 'pending'"),
        ("report_observations", "is_critical", "BOOLEAN DEFAULT 0"),
        ("report_observations", "critical_indicator", "VARCHAR(32)"),
    ]
    with engine.connect() as conn:
        for table, col, col_def in columns_to_ensure:
            res = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            existing_cols = {row[1] for row in res}
            if not existing_cols:
                raise RuntimeError(f"Schema upgrade stopped: required table '{table}' is missing.")
            if col not in existing_cols:
                try:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}"))
                    conn.commit()
                except Exception as exc:
                    raise RuntimeError(f"Schema upgrade failed adding {table}.{col}.") from exc
        try:
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_open_room_slot ON appointments(room_id, starts_at) WHERE room_id IS NOT NULL AND status NOT IN ('cancelled', 'no_show')"))
            conn.commit()
        except Exception as exc:
            raise RuntimeError("Schema upgrade failed creating the active-room conflict index.") from exc


def _migrate_diagnostic_grant_expiry(engine: Engine) -> None:
    """Allow patient result grants to remain active until explicitly revoked."""
    with engine.connect() as conn:
        columns = conn.execute(text("PRAGMA table_info(diagnostic_result_access_grants)")).fetchall()
        expiry = next((row for row in columns if row[1] == "expires_at"), None)
        if not expiry or not expiry[3]:
            return
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()
        try:
            with conn.begin():
                conn.exec_driver_sql("""
                    CREATE TABLE diagnostic_result_access_grants_new (
                        id INTEGER PRIMARY KEY,
                        patient_id INTEGER NOT NULL REFERENCES patients(id),
                        doctor_id INTEGER NOT NULL REFERENCES doctors(id),
                        result_id INTEGER NOT NULL REFERENCES diagnostic_results(id),
                        granted_by_user_id INTEGER NOT NULL REFERENCES users(id),
                        expires_at DATETIME,
                        revoked_at DATETIME,
                        created_at DATETIME
                    )
                """)
                conn.exec_driver_sql("""
                    INSERT INTO diagnostic_result_access_grants_new
                    (id, patient_id, doctor_id, result_id, granted_by_user_id,
                     expires_at, revoked_at, created_at)
                    SELECT id, patient_id, doctor_id, result_id, granted_by_user_id,
                           expires_at, revoked_at, created_at
                    FROM diagnostic_result_access_grants
                """)
                conn.exec_driver_sql("DROP TABLE diagnostic_result_access_grants")
                conn.exec_driver_sql("ALTER TABLE diagnostic_result_access_grants_new RENAME TO diagnostic_result_access_grants")
                conn.exec_driver_sql("CREATE INDEX ix_diag_result_grant_lookup ON diagnostic_result_access_grants (patient_id, doctor_id, result_id)")
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")


def init_db(engine: Engine | None = None) -> Engine:
    engine = engine or create_engine_from_settings()
    Base.metadata.create_all(engine)
    _migrate_additive_columns(engine)
    _migrate_diagnostic_grant_expiry(engine)
    with Session(engine) as session:
        from hms.models import DoctorWorkplace, HealthcareFacility, FacilityStatus
        for workplace in session.scalars(select(DoctorWorkplace).where(DoctorWorkplace.active.is_(True))):
            facility=session.get(HealthcareFacility,workplace.facility_id)
            if facility and facility.status!=FacilityStatus.ACTIVE:
                workplace.active=False
                log_audit(session,action="facility.inactive_workplace_reconciled",actor_user_id=None,
                          entity_type="doctor_workplace",entity_id=workplace.id)
        # These legacy paths granted doctors access without patient authorization or
        # without recording a duration. Preserve the rows for audit, but fail closed.
        legacy = list(session.scalars(select(ReportAccessGrant).where(
            ReportAccessGrant.active.is_(True),
            (ReportAccessGrant.source == "uploader")
            | ((ReportAccessGrant.source == "upload_share") & ReportAccessGrant.expires_at.is_(None)),
        )))
        for grant in legacy:
            grant.active = False
            grant.revoked_at = grant.revoked_at or datetime.utcnow()
            report = session.get(MedicalReport, grant.report_id) if grant.report_id else None
            patient = session.get(Patient, grant.patient_id)
            actor_id = (report.uploader_user_id if grant.source == "uploader" and report else
                        patient.user_id if patient else None)
            log_audit(
                session, action="permission.legacy_grant_disabled", actor_user_id=actor_id,
                entity_type="report_access_grant", entity_id=grant.id,
                details={"patient_id": grant.patient_id, "doctor_id": grant.doctor_id,
                         "legacy_source": grant.source},
            )
        current = session.scalar(select(SchemaVersion).order_by(SchemaVersion.id.desc()))
        if current is None:
            session.add(SchemaVersion(version=CURRENT_SCHEMA_VERSION))
        elif current.version > CURRENT_SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema version {current.version} is newer than this application supports ({CURRENT_SCHEMA_VERSION})."
            )
        elif current.version < CURRENT_SCHEMA_VERSION:
            session.add(SchemaVersion(version=CURRENT_SCHEMA_VERSION))
        seed_reference_data(session)
        session.commit()
    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ping(engine: Engine) -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
