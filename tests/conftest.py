from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from hms.config import Settings
from hms.db import create_engine_from_settings, init_db, make_session_factory
from hms.models import FacilityType, User
from hms.services.auth import bootstrap_admin, register_doctor, register_patient, review_doctor
from hms.services.directory import create_facility


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite:///" + (tmp_path / "test.db").as_posix(),
        upload_dir=tmp_path / "uploads",
        secret_key="test-secret",
        max_upload_bytes=2 * 1024 * 1024,
        allowed_image_exts=frozenset({"png", "jpg", "jpeg", "tif", "tiff", "webp"}),
        tesseract_cmd=None,
        bootstrap_admin_email=None,
        bootstrap_admin_password=None,
    )


@pytest.fixture
def session(settings: Settings) -> Session:
    engine = init_db(create_engine_from_settings(settings))
    factory = make_session_factory(engine)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    s = factory()
    try:
        yield s
        s.commit()
    finally:
        s.close()


@pytest.fixture
def ctx(session: Session, settings: Settings):
    admin = bootstrap_admin(session, "admin@test.local", "AdminPass123!")
    patient = register_patient(
        session, email="pat@test.local", password="PatientPass123!", full_name="Test Patient", phone="5551111"
    )
    doctor = register_doctor(
        session, email="doc@test.local", password="DoctorPass123!", full_name="Dr Test", license_number="L1"
    )
    review_doctor(session, admin, doctor.id, True)
    other = register_doctor(
        session, email="doc2@test.local", password="DoctorPass123!", full_name="Dr Other", license_number="L2"
    )
    review_doctor(session, admin, other.id, True)
    hospital = create_facility(session, admin, name="Test Hospital", facility_type=FacilityType.HOSPITAL, city="X")
    session.flush()
    return {
        "session": session,
        "settings": settings,
        "admin": admin,
        "patient": patient,
        "doctor": doctor,
        "doctor2": other,
        "hospital": hospital,
        "patient_user": session.get(User, patient.user_id),
        "doctor_user": session.get(User, doctor.user_id),
        "doctor2_user": session.get(User, other.user_id),
    }
