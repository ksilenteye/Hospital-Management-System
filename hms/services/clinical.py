from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    Appointment, ClinicalReport, ClinicalReportVersion, Doctor, MedicationCatalogueItem,
    NurseAssignment, NotificationCategory, Patient, Prescription, PrescriptionVersion, Role, User,
)
from hms.services.auth import require_admin, require_approved_doctor, require_patient
from hms.services.notifications import send_notification


REPORT_FIELDS = (
    "presenting_complaints", "symptoms_duration", "relevant_history",
    "examination_findings", "assessment", "treatment_follow_up_plan",
)


def _doctor_encounter(session: Session, user: User, appointment_id: int) -> tuple[Doctor, Appointment]:
    doctor = require_approved_doctor(session, user)
    appointment = session.get(Appointment, appointment_id)
    if appointment is None:
        raise ValidationError("Encounter not found.")
    if appointment.doctor_id != doctor.id:
        raise PermissionDenied("Only the doctor assigned to this encounter can author its clinical documents.")
    if appointment.status not in {"in_progress", "completed"}:
        raise ValidationError("Clinical documents require an appointment in progress or completed.")
    return doctor, appointment


def _content(values: dict[str, str]) -> dict[str, str]:
    return {field: (values.get(field) or "").strip() for field in REPORT_FIELDS}


def _require_final_report(content: dict[str, str]) -> None:
    required = ["presenting_complaints", "assessment", "treatment_follow_up_plan"]
    missing = [key.replace("_", " ") for key in required if not content.get(key)]
    if missing:
        raise ValidationError("Complete these fields before finalizing: " + ", ".join(missing) + ".")


def report_latest_version(session: Session, report: ClinicalReport) -> ClinicalReportVersion | None:
    return session.scalar(select(ClinicalReportVersion).where(
        ClinicalReportVersion.report_id == report.id
    ).order_by(ClinicalReportVersion.version_number.desc()))


def reports_for_appointment(session: Session, user: User, appointment_id: int) -> list[ClinicalReport]:
    doctor, _ = _doctor_encounter(session, user, appointment_id)
    rows = list(session.scalars(select(ClinicalReport).where(
        ClinicalReport.appointment_id == appointment_id, ClinicalReport.doctor_id == doctor.id
    ).order_by(ClinicalReport.created_at)))
    from hms.services.sensitivity import has_restricted_access
    return [r for r in rows if r.sensitivity == "standard" or
            has_restricted_access(session, doctor.id, r.patient_id, "clinical_report", r.id, record_audit=True)]


def save_report_draft(
    session: Session, user: User, appointment_id: int, values: dict[str, str],
    report_id: int | None = None, amendment_of_id: int | None = None,
) -> ClinicalReport:
    doctor, appointment = _doctor_encounter(session, user, appointment_id)
    content = _content(values)
    with session.begin_nested():
        if report_id is None:
            existing_draft = session.scalar(select(ClinicalReport).where(
                ClinicalReport.appointment_id == appointment.id,
                ClinicalReport.doctor_id == doctor.id, ClinicalReport.status == "draft",
            ))
            if existing_draft:
                raise ValidationError("A draft already exists for this encounter; continue editing that draft.")
            if amendment_of_id is not None:
                original = session.get(ClinicalReport, amendment_of_id)
                if original is None or original.appointment_id != appointment.id or original.doctor_id != doctor.id or original.status != "finalized":
                    raise ValidationError("Choose a finalized report from this encounter to amend.")
            report = ClinicalReport(
                patient_id=appointment.patient_id, doctor_id=doctor.id, appointment_id=appointment.id,
                amendment_of_id=amendment_of_id, status="draft", latest_version=0,
            )
            session.add(report)
            session.flush()
        else:
            report = session.get(ClinicalReport, report_id)
            if report is None or report.appointment_id != appointment.id or report.doctor_id != doctor.id:
                raise PermissionDenied("Clinical report does not belong to this encounter.")
            if report.status != "draft":
                raise ValidationError("Finalized reports are immutable. Create an amendment instead.")
        report.latest_version += 1
        report.updated_at = datetime.utcnow()
        version = ClinicalReportVersion(
            report_id=report.id, version_number=report.latest_version, content=content,
            state="draft", created_by_user_id=user.id,
        )
        session.add(version)
        log_audit(session, action="clinical_report.draft_saved", actor_user_id=user.id,
                  entity_type="clinical_report", entity_id=report.id,
                  details={"version": report.latest_version, "appointment_id": appointment.id})
        session.flush()
    return report


def finalize_clinical_report(session: Session, user: User, report_id: int, values: dict[str, str]) -> ClinicalReport:
    report = session.get(ClinicalReport, report_id)
    if report is None:
        raise ValidationError("Clinical report not found.")
    doctor, _ = _doctor_encounter(session, user, report.appointment_id)
    if report.doctor_id != doctor.id:
        raise PermissionDenied("Clinical report does not belong to this doctor.")
    if report.status != "draft":
        raise ValidationError("Finalized reports are immutable. Create an amendment instead.")
    content = _content(values)
    _require_final_report(content)
    with session.begin_nested():
        report.latest_version += 1
        report.status = "finalized"
        report.finalized_at = datetime.utcnow()
        report.updated_at = report.finalized_at
        session.add(ClinicalReportVersion(
            report_id=report.id, version_number=report.latest_version, content=content,
            state="finalized", created_by_user_id=user.id,
        ))
        log_audit(session, action="clinical_report.finalized", actor_user_id=user.id,
                  entity_type="clinical_report", entity_id=report.id,
                  details={"version": report.latest_version, "appointment_id": report.appointment_id})
        session.flush()
    return report


def add_medication_catalogue_item(
    session: Session, admin: User, *, name: str, strength: str,
    dosage_form: str, composition: str | None = None,
) -> MedicationCatalogueItem:
    require_admin(admin)
    fields = {"name": (name or "").strip(), "strength": (strength or "").strip(),
              "dosage form": (dosage_form or "").strip()}
    missing = [label for label, value in fields.items() if not value]
    if missing:
        raise ValidationError("Required catalogue fields: " + ", ".join(missing) + ".")
    existing = session.scalar(select(MedicationCatalogueItem).where(
        MedicationCatalogueItem.name.ilike(fields["name"]),
        MedicationCatalogueItem.strength.ilike(fields["strength"]),
        MedicationCatalogueItem.dosage_form.ilike(fields["dosage form"])))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    item = MedicationCatalogueItem(
        name=fields["name"], strength=fields["strength"], dosage_form=fields["dosage form"],
        composition=(composition or "").strip() or None, created_by_user_id=admin.id,
    )
    session.add(item)
    session.flush()
    log_audit(session, action="admin.medication_catalogue_item_created", actor_user_id=admin.id,
              entity_type="medication_catalogue_item", entity_id=item.id)
    return item


def active_medications(session: Session) -> list[MedicationCatalogueItem]:
    return list(session.scalars(select(MedicationCatalogueItem).where(
        MedicationCatalogueItem.active.is_(True)
    ).order_by(MedicationCatalogueItem.name, MedicationCatalogueItem.strength)))


def prescription_latest_version(session: Session, prescription: Prescription) -> PrescriptionVersion | None:
    return session.scalar(select(PrescriptionVersion).where(
        PrescriptionVersion.prescription_id == prescription.id
    ).order_by(PrescriptionVersion.version_number.desc()))


def prescriptions_for_appointment(session: Session, user: User, appointment_id: int) -> list[Prescription]:
    doctor, _ = _doctor_encounter(session, user, appointment_id)
    rows = list(session.scalars(select(Prescription).where(
        Prescription.appointment_id == appointment_id, Prescription.doctor_id == doctor.id
    ).order_by(Prescription.created_at)))
    from hms.services.sensitivity import has_restricted_access
    superseded = set(session.scalars(select(Prescription.amendment_of_id).where(
        Prescription.status == "finalized", Prescription.amendment_of_id.in_([r.id for r in rows])
    ))) if rows else set()
    return [r for r in rows if r.id not in superseded and (r.sensitivity == "standard" or
            has_restricted_access(session, doctor.id, r.patient_id, "prescription", r.id, record_audit=True))]


def _prescription_snapshot(session: Session, items: list[dict]) -> list[dict]:
    if not items:
        raise ValidationError("Add at least one medicine before saving the prescription.")
    result = []
    for item in items:
        medication = session.get(MedicationCatalogueItem, item.get("medication_id"))
        if medication is None or not medication.active:
            raise ValidationError("Choose an active medicine from the catalogue.")
        result.append({
            "medication_id": medication.id, "name": medication.name,
            "composition": medication.composition, "strength": medication.strength,
            "dosage_form": medication.dosage_form,
            "dose": (item.get("dose") or "").strip(),
            "route": (item.get("route") or "").strip(),
            "frequency": (item.get("frequency") or "").strip(),
            "duration": (item.get("duration") or "").strip(),
            "instructions": (item.get("instructions") or "").strip(),
        })
    return result


def _require_complete_prescription(items: list[dict]) -> None:
    for index, item in enumerate(items, 1):
        missing = [key for key in ("dose", "route", "frequency", "duration") if not item.get(key)]
        if missing:
            raise ValidationError(f"Medicine {index}: complete " + ", ".join(missing) + ".")


def save_prescription_draft(
    session: Session, user: User, appointment_id: int, items: list[dict],
    prescription_id: int | None = None, amendment_of_id: int | None = None,
) -> Prescription:
    doctor, appointment = _doctor_encounter(session, user, appointment_id)
    snapshot = _prescription_snapshot(session, items)
    with session.begin_nested():
        if prescription_id is None:
            existing = session.scalar(select(Prescription).where(
                Prescription.appointment_id == appointment.id, Prescription.doctor_id == doctor.id,
                Prescription.status == "draft",
            ))
            if existing:
                raise ValidationError("A prescription draft already exists for this encounter; continue editing it.")
            if amendment_of_id is not None:
                original = session.get(Prescription, amendment_of_id)
                if original is None or original.appointment_id != appointment.id or original.doctor_id != doctor.id or original.status != "finalized":
                    raise ValidationError("Choose a finalized prescription from this encounter to amend.")
            prescription = Prescription(
                patient_id=appointment.patient_id, doctor_id=doctor.id, appointment_id=appointment.id,
                amendment_of_id=amendment_of_id, status="draft", latest_version=0,
            )
            session.add(prescription)
            session.flush()
        else:
            prescription = session.get(Prescription, prescription_id)
            if prescription is None or prescription.appointment_id != appointment.id or prescription.doctor_id != doctor.id:
                raise PermissionDenied("Prescription does not belong to this encounter.")
            if prescription.status != "draft":
                raise ValidationError("Finalized prescriptions are immutable. Create an amendment instead.")
        prescription.latest_version += 1
        prescription.updated_at = datetime.utcnow()
        session.add(PrescriptionVersion(
            prescription_id=prescription.id, version_number=prescription.latest_version,
            items=snapshot, state="draft", created_by_user_id=user.id,
        ))
        log_audit(session, action="prescription.draft_saved", actor_user_id=user.id,
                  entity_type="prescription", entity_id=prescription.id,
                  details={"version": prescription.latest_version, "appointment_id": appointment.id})
        session.flush()
    return prescription


def finalize_prescription(session: Session, user: User, prescription_id: int, items: list[dict]) -> Prescription:
    prescription = session.get(Prescription, prescription_id)
    if prescription is None:
        raise ValidationError("Prescription not found.")
    doctor, _ = _doctor_encounter(session, user, prescription.appointment_id)
    if prescription.doctor_id != doctor.id:
        raise PermissionDenied("Prescription does not belong to this doctor.")
    if prescription.status != "draft":
        raise ValidationError("Finalized prescriptions are immutable. Create an amendment instead.")
    snapshot = _prescription_snapshot(session, items)
    _require_complete_prescription(snapshot)
    with session.begin_nested():
        prescription.latest_version += 1
        prescription.status = "finalized"
        prescription.finalized_at = datetime.utcnow()
        prescription.updated_at = prescription.finalized_at
        session.add(PrescriptionVersion(
            prescription_id=prescription.id, version_number=prescription.latest_version,
            items=snapshot, state="finalized", created_by_user_id=user.id,
        ))
        log_audit(session, action="prescription.finalized", actor_user_id=user.id,
                  entity_type="prescription", entity_id=prescription.id,
                  details={"version": prescription.latest_version, "appointment_id": prescription.appointment_id})
        session.flush()
    for nurse_id in session.scalars(select(NurseAssignment.nurse_user_id).where(
        NurseAssignment.patient_id == prescription.patient_id,
        NurseAssignment.active.is_(True),
    )):
        send_notification(
            session, recipient_user_id=nurse_id, title="New finalized medication order",
            message="A clinician finalized a medication order for an assigned patient. Review the prescription before any administration.",
            category=NotificationCategory.MEDICATION, entity_type="prescription", entity_id=prescription.id,
            dedupe_key=f"prescription-finalized-nurse-{prescription.id}",
        )
    return prescription


def patient_finalized_documents(session: Session, user: User, patient_id: int) -> tuple[list[ClinicalReport], list[Prescription]]:
    patient = require_patient(session, user)
    if patient.id != patient_id:
        raise PermissionDenied("Cannot view another patient's released clinical documents.")
    reports = list(session.scalars(select(ClinicalReport).where(
        ClinicalReport.patient_id == patient.id, ClinicalReport.status == "finalized"
    ).order_by(ClinicalReport.finalized_at.desc())))
    superseded_ids = set(session.scalars(select(Prescription.amendment_of_id).where(
        Prescription.patient_id == patient.id, Prescription.status == "finalized",
        Prescription.amendment_of_id.is_not(None),
    )))
    prescriptions = list(session.scalars(select(Prescription).where(
        Prescription.patient_id == patient.id, Prescription.status == "finalized",
        ~Prescription.id.in_(superseded_ids) if superseded_ids else True,
    ).order_by(Prescription.finalized_at.desc())))
    return reports, prescriptions
