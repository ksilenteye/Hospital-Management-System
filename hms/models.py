from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Index,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Role(str, enum.Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"
    NURSE = "nurse"


class AccountStatus(str, enum.Enum):
    ACTIVE = "active"
    PENDING = "pending"
    SUSPENDED = "suspended"
    REJECTED = "rejected"


class ApprovalStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class FacilityType(str, enum.Enum):
    HOSPITAL = "hospital"
    CLINIC = "clinic"


class FacilityStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    INACTIVE = "inactive"


class ObservationSource(str, enum.Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    REPORT_EXTRACTION = "report_extraction"
    NURSE = "nurse"


class ReviewStatus(str, enum.Enum):
    SUBMITTED = "submitted"
    CLINICALLY_REVIEWED = "clinically_reviewed"
    REQUIRES_CORRECTION = "requires_correction"


class CorrectionStatus(str, enum.Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class RequestStatus(str, enum.Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class AccessDirection(str, enum.Enum):
    PATIENT_TO_DOCTOR = "patient_to_doctor"
    DOCTOR_TO_PATIENT = "doctor_to_patient"


class GrantType(str, enum.Enum):
    REPORT = "report"
    CATEGORY = "category"
    TRANSFER = "transfer"


class ProcessingStatus(str, enum.Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    EXTRACTED = "extracted"
    FAILED = "failed"


class TransferStatus(str, enum.Enum):
    AWAITING_CONSENT = "awaiting_consent"
    PENDING_RECIPIENT = "pending_recipient"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Urgency(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SchemaVersion(Base):
    __tablename__ = "schema_version"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(Enum(Role), nullable=False, index=True)
    account_status: Mapped[AccountStatus] = mapped_column(Enum(AccountStatus), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    session_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    patient: Mapped[Patient | None] = relationship(
        back_populates="user", uselist=False, foreign_keys="Patient.user_id"
    )
    doctor: Mapped[Doctor | None] = relationship(
        back_populates="user",
        uselist=False,
        foreign_keys="Doctor.user_id",
    )


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    patient_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    date_of_birth: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    sex: Mapped[str | None] = mapped_column(String(32), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    blood_group: Mapped[str | None] = mapped_column(String(8), nullable=True)
    emergency_contact_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    identity_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    identity_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    identity_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    identity_review_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="patient", foreign_keys=[user_id])


class Doctor(Base):
    __tablename__ = "doctors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    doctor_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    qualification: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    years_experience: Mapped[int | None] = mapped_column(Integer, nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    minimum_appointments_per_hour: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_status: Mapped[ApprovalStatus] = mapped_column(Enum(ApprovalStatus), nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    user: Mapped[User] = relationship(back_populates="doctor", foreign_keys=[user_id])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewed_by])
    specializations: Mapped[list[DoctorSpecialization]] = relationship(back_populates="doctor")
    workplaces: Mapped[list[DoctorWorkplace]] = relationship(back_populates="doctor")


class StaffInvitation(Base):
    __tablename__ = "staff_invitations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role: Mapped[Role] = mapped_column(Enum(Role), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    license_number: Mapped[str] = mapped_column(String(64), nullable=False)
    qualification: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    specialization_ids: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PatientDuplicateReview(Base):
    __tablename__ = "patient_duplicate_reviews"
    __table_args__ = (UniqueConstraint("patient_id", "candidate_patient_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    candidate_patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Nurse(Base):
    __tablename__ = "nurses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NurseAssignment(Base):
    __tablename__ = "nurse_assignments"
    __table_args__ = (UniqueConstraint("nurse_user_id", "patient_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    assigned_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DoctorNurseAssignment(Base):
    """Administrator-controlled nurse membership in one doctor's appointment queue."""
    __tablename__ = "doctor_nurse_assignments"
    __table_args__ = (UniqueConstraint("doctor_id", "nurse_user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    assigned_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NursingTaskType(Base):
    __tablename__ = "nursing_task_types"
    __table_args__ = (UniqueConstraint("category", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NursingTask(Base):
    __tablename__ = "nursing_tasks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    category: Mapped[str] = mapped_column(String(48), default="general_nursing", nullable=False)
    task_type_id: Mapped[int | None] = mapped_column(ForeignKey("nursing_task_types.id"), nullable=True)
    ordering_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (
        Index("uq_open_doctor_slot", "doctor_id", "starts_at", unique=True,
              sqlite_where=text("status NOT IN ('cancelled', 'no_show')"),
              postgresql_where=text("status NOT IN ('cancelled', 'no_show')")),
        Index("uq_open_room_slot", "room_id", "starts_at", unique=True,
              sqlite_where=text("room_id IS NOT NULL AND status NOT IN ('cancelled', 'no_show')"),
              postgresql_where=text("room_id IS NOT NULL AND status NOT IN ('cancelled', 'no_show')")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    room_id: Mapped[int | None] = mapped_column(ForeignKey("facility_rooms.id"), nullable=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    needs_reschedule: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    absence_leave_id: Mapped[int | None] = mapped_column(ForeignKey("doctor_leaves.id"), nullable=True)
    appointment_type: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="booked", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ClinicalReport(Base):
    __tablename__ = "clinical_reports"
    __table_args__ = (Index(
        "uq_clinical_report_open_draft", "appointment_id", "doctor_id", unique=True,
        sqlite_where=text("status = 'draft'"), postgresql_where=text("status = 'draft'"),
    ),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), nullable=False, index=True)
    amendment_of_id: Mapped[int | None] = mapped_column(ForeignKey("clinical_reports.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    latest_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ClinicalReportVersion(Base):
    __tablename__ = "clinical_report_versions"
    __table_args__ = (UniqueConstraint("report_id", "version_number"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("clinical_reports.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MedicationCatalogueItem(Base):
    __tablename__ = "medication_catalogue"
    __table_args__ = (UniqueConstraint("name", "strength", "dosage_form"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    composition: Mapped[str | None] = mapped_column(String(255), nullable=True)
    strength: Mapped[str] = mapped_column(String(120), nullable=False)
    dosage_form: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Prescription(Base):
    __tablename__ = "prescriptions"
    __table_args__ = (Index(
        "uq_prescription_open_draft", "appointment_id", "doctor_id", unique=True,
        sqlite_where=text("status = 'draft'"), postgresql_where=text("status = 'draft'"),
    ),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), nullable=False, index=True)
    amendment_of_id: Mapped[int | None] = mapped_column(ForeignKey("prescriptions.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    latest_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class PrescriptionVersion(Base):
    __tablename__ = "prescription_versions"
    __table_args__ = (UniqueConstraint("prescription_id", "version_number"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prescription_id: Mapped[int] = mapped_column(ForeignKey("prescriptions.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    items: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MedicationAdministration(Base):
    __tablename__ = "medication_administrations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    prescription_id: Mapped[int] = mapped_column(ForeignKey("prescriptions.id"), nullable=False, index=True)
    prescription_version_id: Mapped[int] = mapped_column(ForeignKey("prescription_versions.id"), nullable=False)
    prescription_item_index: Mapped[int] = mapped_column(Integer, nullable=False)
    nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    actual_dose: Mapped[str | None] = mapped_column(String(120), nullable=True)
    actual_route: Mapped[str | None] = mapped_column(String(80), nullable=True)
    event_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    patient_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ShiftHandover(Base):
    __tablename__ = "shift_handovers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    outgoing_nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    incoming_nurse_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    current_care_status: Mapped[str] = mapped_column(Text, nullable=False)
    outstanding_task_ids: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    pending_medication_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    follow_up_observation_ids: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    care_updates: Mapped[str | None] = mapped_column(Text, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

class Specialization(Base):
    __tablename__ = "specializations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)


class DoctorSpecialization(Base):
    __tablename__ = "doctor_specializations"
    __table_args__ = (UniqueConstraint("doctor_id", "specialization_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    specialization_id: Mapped[int] = mapped_column(ForeignKey("specializations.id"), nullable=False)
    doctor: Mapped[Doctor] = relationship(back_populates="specializations")
    specialization: Mapped[Specialization] = relationship()


class HealthcareFacility(Base):
    __tablename__ = "healthcare_facilities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    facility_type: Mapped[FacilityType] = mapped_column(Enum(FacilityType), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[FacilityStatus] = mapped_column(Enum(FacilityStatus), nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("facility_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class FacilityRequest(Base):
    __tablename__ = "facility_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requesting_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    facility_type: Mapped[FacilityType] = mapped_column(Enum(FacilityType), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[RequestStatus] = mapped_column(Enum(RequestStatus), nullable=False, default=RequestStatus.PENDING)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_facility_id: Mapped[int | None] = mapped_column(ForeignKey("healthcare_facilities.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DoctorWorkplace(Base):
    __tablename__ = "doctor_workplaces"
    __table_args__ = (UniqueConstraint("doctor_id", "facility_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id"), nullable=False)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    doctor: Mapped[Doctor] = relationship(back_populates="workplaces")
    facility: Mapped[HealthcareFacility] = relationship()


class ObservationType(Base):
    __tablename__ = "observation_types"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    value_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    default_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)


class PatientObservation(Base):
    __tablename__ = "patient_observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    type_id: Mapped[int] = mapped_column(ForeignKey("observation_types.id"), nullable=False)
    source: Mapped[ObservationSource] = mapped_column(Enum(ObservationSource), nullable=False)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    source_report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id"), nullable=True)
    measurement_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    review_status: Mapped[ReviewStatus] = mapped_column(Enum(ReviewStatus), nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conflict_detected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    conflict_group_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    type: Mapped[ObservationType] = relationship()
    versions: Mapped[list[ObservationVersion]] = relationship(back_populates="observation")


class ObservationVersion(Base):
    __tablename__ = "observation_versions"
    __table_args__ = (UniqueConstraint("observation_id", "version_no"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("patient_observations.id"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    value_numeric: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_value_numeric: Mapped[float | None] = mapped_column(Float, nullable=True)
    original_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    conversion_formula: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reference_range: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    observation: Mapped[PatientObservation] = relationship(back_populates="versions")


class CorrectionRequest(Base):
    __tablename__ = "correction_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("patient_observations.id"), nullable=False, index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    proposed_numeric: Mapped[float | None] = mapped_column(Float, nullable=True)
    proposed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    proposed_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[CorrectionStatus] = mapped_column(Enum(CorrectionStatus), nullable=False)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_version_id: Mapped[int | None] = mapped_column(ForeignKey("observation_versions.id"), nullable=True)
    reminder_3d_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminder_7d_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ClinicalEntry(Base):
    __tablename__ = "clinical_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    author_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    superseded_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class DoctorSchedule(Base):
    __tablename__ = "doctor_schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    workplace_id: Mapped[int] = mapped_column(ForeignKey("doctor_workplaces.id"), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_duration_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    appointments_per_hour: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    on_leave: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DoctorScheduleException(Base):
    __tablename__ = "doctor_schedule_exceptions"
    __table_args__ = (UniqueConstraint("doctor_id", "workplace_id", "schedule_date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    workplace_id: Mapped[int] = mapped_column(ForeignKey("doctor_workplaces.id"), nullable=False)
    schedule_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    start_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    slot_duration_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    appointments_per_hour: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DoctorAvailability(Base):
    __tablename__ = "doctor_availability"
    __table_args__ = (UniqueConstraint("doctor_id", "workplace_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    workplace_id: Mapped[int] = mapped_column(ForeignKey("doctor_workplaces.id"), nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DoctorAttendance(Base):
    __tablename__ = "doctor_attendance"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    workplace_id: Mapped[int] = mapped_column(ForeignKey("doctor_workplaces.id"), nullable=False)
    check_in_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    check_out_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AccessRequest(Base):
    __tablename__ = "access_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    direction: Mapped[AccessDirection] = mapped_column(Enum(AccessDirection), nullable=False)
    status: Mapped[RequestStatus] = mapped_column(Enum(RequestStatus), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DoctorPatientAccess(Base):
    __tablename__ = "doctor_patient_access"
    __table_args__ = (Index("ix_dpa_pair", "doctor_id", "patient_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_transfers: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MedicalReport(Base):
    __tablename__ = "medical_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    uploader_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    report_type: Mapped[str] = mapped_column(String(64), nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    report_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=datetime.utcnow)
    processing_status: Mapped[ProcessingStatus] = mapped_column(Enum(ProcessingStatus), nullable=False)
    clinical_review_status: Mapped[ReviewStatus] = mapped_column(Enum(ReviewStatus), nullable=False)
    processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_canonical: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    canonical_report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id"), nullable=True)
    duplicate_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    superseded_by_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id"), nullable=True)


class ReportAccessGrant(Base):
    __tablename__ = "report_access_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    grant_type: Mapped[GrantType] = mapped_column(Enum(GrantType), nullable=False)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id"), nullable=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applies_to_uploaded_before: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="patient", nullable=False)


class ObservationAccessGrant(Base):
    """Patient authorization for one observation; never grants category access."""
    __tablename__ = "observation_access_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("patient_observations.id"), nullable=False, index=True)
    relationship_id: Mapped[int | None] = mapped_column(ForeignKey("doctor_patient_access.id"), nullable=True)
    granted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ClinicalEntryAccessGrant(Base):
    """Patient authorization for one history entry; does not grant other records."""
    __tablename__ = "clinical_entry_access_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("clinical_entries.id"), nullable=False, index=True)
    relationship_id: Mapped[int | None] = mapped_column(ForeignKey("doctor_patient_access.id"), nullable=True)
    granted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AccessHistory(Base):
    __tablename__ = "access_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"), nullable=True)
    doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("medical_reports.id"), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EmergencyAccessRequest(Base):
    __tablename__ = "emergency_access_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    urgency: Mapped[Urgency] = mapped_column(Enum(Urgency), nullable=False)
    clinical_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_scope: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[RequestStatus] = mapped_column(Enum(RequestStatus), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EmergencyAccessGrant(Base):
    __tablename__ = "emergency_access_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("emergency_access_requests.id"), nullable=False)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False)
    approved_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_scope: Mapped[dict] = mapped_column(JSON, nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_review_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)


class EmergencyPostReview(Base):
    __tablename__ = "emergency_post_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grant_id: Mapped[int] = mapped_column(ForeignKey("emergency_access_grants.id"), unique=True, nullable=False)
    reviewer_admin_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    is_justified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    governance_notes: Mapped[str] = mapped_column(Text, nullable=False)
    corrective_action_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    grant: Mapped[EmergencyAccessGrant] = relationship()


class EmergencyDisclosure(Base):
    __tablename__ = "emergency_disclosures"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grant_id: Mapped[int] = mapped_column(ForeignKey("emergency_access_grants.id"), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PatientTransfer(Base):
    __tablename__ = "patient_transfers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    sending_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    receiving_doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    authorization_basis: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[TransferStatus] = mapped_column(Enum(TransferStatus), nullable=False)
    patient_consented_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    items: Mapped[list[PatientTransferItem]] = relationship(back_populates="transfer")


class PatientTransferItem(Base):
    __tablename__ = "patient_transfer_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transfer_id: Mapped[int] = mapped_column(ForeignKey("patient_transfers.id"), nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    item_id: Mapped[int] = mapped_column(Integer, nullable=False)
    transfer: Mapped[PatientTransfer] = relationship(back_populates="items")


class ReportExtraction(Base):
    __tablename__ = "report_extractions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tesseract_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ReportObservation(Base):
    __tablename__ = "report_observations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False, index=True)
    extraction_id: Mapped[int] = mapped_column(ForeignKey("report_extractions.id"), nullable=False)
    test_name: Mapped[str] = mapped_column(String(200), nullable=False)
    value_text: Mapped[str | None] = mapped_column(String(120), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reference_range: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    critical_indicator: Mapped[str | None] = mapped_column(String(32), nullable=True)


class ReportReviewHistory(Base):
    __tablename__ = "report_review_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_status: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DuplicateMatchTier(str, enum.Enum):
    EXACT_HASH = "exact_hash"
    CONTENT_SIMILARITY = "content_similarity"
    METADATA_OVERLAP = "metadata_overlap"


class DuplicateWarningLevel(str, enum.Enum):
    LEVEL_1_EXACT = "level_1_exact"
    LEVEL_2_HIGH = "level_2_high"
    LEVEL_3_POSSIBLE = "level_3_possible"


class DuplicateCandidateStatus(str, enum.Enum):
    DETECTED = "detected"
    CONFIRMED_DUPLICATE = "confirmed_duplicate"
    CONFIRMED_AMENDMENT = "confirmed_amendment"
    DISMISSED_DIFFERENT = "dismissed_different"


class ReportDuplicateCandidate(Base):
    __tablename__ = "report_duplicate_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    new_report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False, index=True)
    existing_report_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False, index=True)
    match_tier: Mapped[DuplicateMatchTier] = mapped_column(Enum(DuplicateMatchTier), nullable=False)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    warning_level: Mapped[DuplicateWarningLevel] = mapped_column(Enum(DuplicateWarningLevel), nullable=False)
    status: Mapped[DuplicateCandidateStatus] = mapped_column(
        Enum(DuplicateCandidateStatus), default=DuplicateCandidateStatus.DETECTED, nullable=False
    )
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class CanonicalReassignmentHistory(Base):
    __tablename__ = "canonical_reassignment_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    previous_canonical_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False)
    new_canonical_id: Mapped[int] = mapped_column(ForeignKey("medical_reports.id"), nullable=False)
    reassigned_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    reassigned_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EscalationStatus(str, enum.Enum):
    PENDING = "pending"
    ESCALATED = "escalated"
    ACKNOWLEDGED = "acknowledged"
    TIMED_OUT = "timed_out"


class CriticalEscalationEvent(Base):
    __tablename__ = "critical_escalation_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("patient_observations.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    primary_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    escalated_to_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[EscalationStatus] = mapped_column(Enum(EscalationStatus), default=EscalationStatus.PENDING, nullable=False)
    triggered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class AcknowledgementType(str, enum.Enum):
    DIGITAL = "digital"
    VERBAL_PHONE = "verbal_phone"
    VERBAL_IN_PERSON = "verbal_in_person"


class ClinicalAcknowledgement(Base):
    __tablename__ = "clinical_acknowledgements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ack_type: Mapped[AcknowledgementType] = mapped_column(Enum(AcknowledgementType), nullable=False)
    acknowledged_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    counterparty_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NotificationCategory(str, enum.Enum):
    CRITICAL_ALERT = "critical_alert"
    ACCESS_REQUEST = "access_request"
    TRANSFER = "transfer"
    EMERGENCY = "emergency"
    REPORT_REVIEW = "report_review"
    SYSTEM = "system"
    NURSING_TASK = "nursing_task"
    APPOINTMENT = "appointment"
    HANDOVER = "handover"
    MEDICATION = "medication"


class NotificationChannel(str, enum.Enum):
    IN_APP = "in_app"
    SMS = "sms"
    EMAIL = "email"


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("recipient_user_id", "dedupe_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    recipient_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[NotificationCategory] = mapped_column(Enum(NotificationCategory), nullable=False)
    channel: Mapped[NotificationChannel] = mapped_column(Enum(NotificationChannel), default=NotificationChannel.IN_APP, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dispatch_status: Mapped[str] = mapped_column(String(32), default="delivered", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(180), nullable=True)


class FacilityRoom(Base):
    __tablename__ = "facility_rooms"
    __table_args__ = (UniqueConstraint("facility_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DoctorLeave(Base):
    __tablename__ = "doctor_leaves"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="approved", nullable=False)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WardRoundVisit(Base):
    __tablename__ = "ward_round_visits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admission_id: Mapped[int] = mapped_column(ForeignKey("admissions.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Ward(Base):
    __tablename__ = "wards"
    __table_args__ = (UniqueConstraint("facility_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("healthcare_facilities.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Bed(Base):
    __tablename__ = "beds"
    __table_args__ = (UniqueConstraint("ward_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ward_id: Mapped[int] = mapped_column(ForeignKey("wards.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Admission(Base):
    __tablename__ = "admissions"
    __table_args__ = (
        Index("uq_admission_one_open", "patient_id", unique=True,
              sqlite_where=text("status = 'admitted'"), postgresql_where=text("status = 'admitted'")),
        Index("uq_admission_open_bed", "bed_id", unique=True,
              sqlite_where=text("status = 'admitted'"), postgresql_where=text("status = 'admitted'")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    bed_id: Mapped[int] = mapped_column(ForeignKey("beds.id"), nullable=False, index=True)
    treating_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    admitted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    admission_reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="admitted", nullable=False)
    admitted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    discharged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discharge_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class AdmissionHistory(Base):
    __tablename__ = "admission_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admission_id: Mapped[int] = mapped_column(ForeignKey("admissions.id"), nullable=False, index=True)
    from_bed_id: Mapped[int | None] = mapped_column(ForeignKey("beds.id"), nullable=True)
    to_bed_id: Mapped[int | None] = mapped_column(ForeignKey("beds.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DiagnosticService(Base):
    __tablename__ = "diagnostic_services"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False)
    requires_referral: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class DiagnosticBooking(Base):
    __tablename__ = "diagnostic_bookings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_services.id"), nullable=False, index=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_slots.id"), nullable=False, index=True)
    referral_id: Mapped[int | None] = mapped_column(ForeignKey("diagnostic_referrals.id"), nullable=True)
    referred_by_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), default="booked", nullable=False)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DiagnosticResult(Base):
    __tablename__ = "diagnostic_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_bookings.id"), nullable=False, unique=True)
    entered_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    result_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_type: Mapped[str] = mapped_column(String(24), default="text", nullable=False)
    test_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    readings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    sensitivity: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending_verification", nullable=False)
    verified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DiagnosticResultVersion(Base):
    __tablename__ = "diagnostic_result_versions"
    __table_args__ = (UniqueConstraint("result_id", "version_number"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_results.id"), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    result_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_type: Mapped[str] = mapped_column(String(24), nullable=False)
    test_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    readings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    edited_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    edit_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DiagnosticResultAccessGrant(Base):
    __tablename__ = "diagnostic_result_access_grants"
    __table_args__ = (Index("ix_diag_result_grant_lookup", "patient_id", "doctor_id", "result_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    result_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_results.id"), nullable=False, index=True)
    granted_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AIModelRegistry(Base):
    __tablename__ = "ai_model_registry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    model_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    architecture: Mapped[str] = mapped_column(String(120), nullable=False)
    input_type: Mapped[str] = mapped_column(String(24), nullable=False)
    supported_service_types: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    class_labels: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(String(120), nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    availability_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"
    __table_args__ = (
        Index("ix_ai_analysis_result_status", "diagnostic_result_id", "status"),
        Index("uq_ai_analysis_running", "diagnostic_result_id", "doctor_id", "model_id",
              unique=True, sqlite_where=text("status = 'running'")),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    diagnostic_result_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_results.id"), nullable=False, index=True)
    result_version_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_result_versions.id"), nullable=False)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("ai_model_registry.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="running", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class AIPrediction(Base):
    __tablename__ = "ai_predictions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("ai_analyses.id"), unique=True, nullable=False, index=True)
    predicted_class: Mapped[str] = mapped_column(String(160), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    class_scores: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    feature_contributions: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    explanation_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    model_output_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    heatmap_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AIDoctorReview(Base):
    __tablename__ = "ai_doctor_reviews"
    __table_args__ = (UniqueConstraint("analysis_id", "doctor_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("ai_analyses.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    review_status: Mapped[str] = mapped_column(String(40), nullable=False)
    agreement: Mapped[str] = mapped_column(String(32), nullable=False)
    interpretation: Mapped[str] = mapped_column(Text, nullable=False)
    additional_observations: Mapped[str | None] = mapped_column(Text, nullable=True)
    clinical_assessment: Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class DiagnosticSlot(Base):
    __tablename__ = "diagnostic_slots"
    __table_args__ = (UniqueConstraint("service_id", "starts_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_services.id"), nullable=False, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reserved_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DiagnosticReferral(Base):
    __tablename__ = "diagnostic_referrals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("diagnostic_services.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PrivacyRequest(Base):
    __tablename__ = "privacy_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    target_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"), nullable=True)
    target_record_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_record_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RestrictedRecordAccess(Base):
    __tablename__ = "restricted_record_access"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    record_type: Mapped[str] = mapped_column(String(32), nullable=False)
    record_id: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    authorized_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScribeConsent(Base):
    __tablename__ = "scribe_consents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), nullable=False, index=True)
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    consented: Mapped[bool] = mapped_column(Boolean, nullable=False)
    consented_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ClinicalScribeSession(Base):
    __tablename__ = "clinical_scribe_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), nullable=False, index=True)
    doctor_id: Mapped[int] = mapped_column(ForeignKey("doctors.id"), nullable=False, index=True)
    consent_id: Mapped[int] = mapped_column(ForeignKey("scribe_consents.id"), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="recording", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_items: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    approved_items: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviewed_by_doctor_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ScribeAuditEvent(Base):
    __tablename__ = "scribe_audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("clinical_scribe_sessions.id"), nullable=False, index=True)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ProxyRelationship(str, enum.Enum):
    PARENT = "parent"
    LEGAL_GUARDIAN = "legal_guardian"
    POWER_OF_ATTORNEY = "power_of_attorney"
    HEALTHCARE_SURROGATE = "healthcare_surrogate"


class ProxyScope(str, enum.Enum):
    FULL_MANAGEMENT = "full_management"
    CLINICAL_VIEW_ONLY = "clinical_view_only"
    ADMINISTRATIVE_ONLY = "administrative_only"


class PatientLegalProxy(Base):
    __tablename__ = "patient_legal_proxies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), nullable=False, index=True)
    proxy_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    relationship_type: Mapped[ProxyRelationship] = mapped_column(Enum(ProxyRelationship), nullable=False)
    scope: Mapped[ProxyScope] = mapped_column(Enum(ProxyScope), default=ProxyScope.FULL_MANAGEMENT, nullable=False)
    authorization_document_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    approved_by_admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class InvestigationStatus(str, enum.Enum):
    OPEN = "open"
    UNDER_SENIOR_REVIEW = "under_senior_review"
    APPEALED = "appealed"
    RESOLVED_JUSTIFIED = "resolved_justified"
    RESOLVED_SANCTION = "resolved_sanction"


class EmergencyInvestigation(Base):
    __tablename__ = "emergency_investigations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grant_id: Mapped[int] = mapped_column(ForeignKey("emergency_access_grants.id"), unique=True, nullable=False)
    initiated_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    senior_reviewer_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[InvestigationStatus] = mapped_column(Enum(InvestigationStatus), default=InvestigationStatus.OPEN, nullable=False)
    findings: Mapped[str | None] = mapped_column(Text, nullable=True)
    doctor_appeal_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    patient_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
