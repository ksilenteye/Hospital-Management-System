from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from hms.db import create_engine_from_settings, init_db
from hms.models import (
    ClinicalEntry, GrantType, MedicalReport, ObservationVersion, PatientObservation,
    ProcessingStatus, ReportAccessGrant, ReviewStatus,
)
from hms.services.health import record_observation


def test_additive_access_migration_preserves_rows_and_disables_implicit_legacy_grants(ctx, tmp_path):
    source_session = ctx["session"]
    patient, doctor = ctx["patient"], ctx["doctor"]
    report = MedicalReport(
        report_code="RPT-LEGACY-0001", patient_id=patient.id, uploader_user_id=patient.user_id,
        original_filename="legacy.pdf", stored_path="legacy.pdf", mime_type="application/pdf",
        file_size=10, file_hash="a" * 64, report_type="other",
        processing_status=ProcessingStatus.PENDING, clinical_review_status=ReviewStatus.SUBMITTED,
    )
    source_session.add(report)
    source_session.flush()
    observation = record_observation(
        source_session, ctx["patient_user"], patient_id=patient.id, type_code="weight",
        measurement_at=datetime(2026, 10, 27, 1, 7),
        value_numeric=70, unit="kg",
    )
    history_entry = ClinicalEntry(
        patient_id=patient.id, category="condition", payload={"description": "legacy"},
        author_user_id=patient.user_id,
    )
    source_session.add(history_entry)
    source_session.flush()
    for source in ("uploader", "upload_share"):
        source_session.add(ReportAccessGrant(
            patient_id=patient.id, doctor_id=doctor.id, grant_type=GrantType.REPORT,
            report_id=report.id, active=True, expires_at=None, source=source,
        ))
    source_session.commit()

    source_path = Path(ctx["settings"].database_url.removeprefix("sqlite:///"))
    copied_path = tmp_path / "existing-hms-copy.db"
    shutil.copy2(source_path, copied_path)

    # Simulate the previous schema: the new grant tables are absent in this copy.
    import sqlite3

    with sqlite3.connect(copied_path) as conn:
        conn.execute("DROP TABLE IF EXISTS observation_access_grants")
        conn.execute("DROP TABLE IF EXISTS clinical_entry_access_grants")
        conn.commit()

    settings = replace(ctx["settings"], database_url="sqlite:///" + copied_path.as_posix())
    migrated_engine = init_db(create_engine_from_settings(settings))
    with Session(migrated_engine) as migrated:
        grants = list(migrated.scalars(select(ReportAccessGrant).order_by(ReportAccessGrant.id)))
        assert len(grants) == 2
        assert all(not grant.active and grant.revoked_at is not None for grant in grants)
        assert migrated.get(MedicalReport, report.id) is not None
        assert migrated.get(PatientObservation, observation.id) is not None
        assert migrated.scalar(select(ObservationVersion).where(
            ObservationVersion.observation_id == observation.id
        )) is not None
        assert migrated.get(ClinicalEntry, history_entry.id) is not None
        assert migrated.get(type(patient), patient.id) is not None
        assert migrated.get(type(doctor), doctor.id) is not None
        tables = inspect(migrated_engine).get_table_names()
        assert "observation_access_grants" in tables
        assert "clinical_entry_access_grants" in tables


def test_diagnostic_grant_expiry_migration_allows_until_revoked(ctx, tmp_path):
    source_path = Path(ctx["settings"].database_url.removeprefix("sqlite:///"))
    copied_path = tmp_path / "hms-diagnostic-grant-v14.db"
    shutil.copy2(source_path, copied_path)
    import sqlite3

    with sqlite3.connect(copied_path) as conn:
        conn.execute("DROP TABLE IF EXISTS diagnostic_result_access_grants")
        conn.execute("""
            CREATE TABLE diagnostic_result_access_grants (
                id INTEGER PRIMARY KEY,
                patient_id INTEGER NOT NULL REFERENCES patients(id),
                doctor_id INTEGER NOT NULL REFERENCES doctors(id),
                result_id INTEGER NOT NULL REFERENCES diagnostic_results(id),
                granted_by_user_id INTEGER NOT NULL REFERENCES users(id),
                expires_at DATETIME NOT NULL,
                revoked_at DATETIME,
                created_at DATETIME
            )
        """)
        conn.execute("CREATE INDEX ix_diag_result_grant_lookup ON diagnostic_result_access_grants (patient_id, doctor_id, result_id)")
        conn.commit()

    settings = replace(ctx["settings"], database_url="sqlite:///" + copied_path.as_posix())
    migrated_engine = init_db(create_engine_from_settings(settings))
    with migrated_engine.connect() as conn:
        columns = conn.exec_driver_sql("PRAGMA table_info(diagnostic_result_access_grants)").fetchall()
    expires = next(row for row in columns if row[1] == "expires_at")
    assert expires[3] == 0
