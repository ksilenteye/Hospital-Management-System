from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (AccountStatus, Doctor, DoctorNurseAssignment, DoctorPatientAccess, Nurse, NurseAssignment,
                        NursingTask, NursingTaskType, Patient, Role, User, NotificationCategory)
from hms.security import hash_password, validate_password_strength
from hms.services.auth import require_admin, require_approved_doctor, require_user
from hms.services.notifications import send_notification


NURSING_TASK_CATEGORIES = {
    "observation", "medication", "patient_preparation", "procedure_assistance",
    "general_nursing", "follow_up",
}


def add_task_type(session: Session, admin: User, category: str, name: str) -> NursingTaskType:
    require_admin(admin)
    category = (category or "").strip().lower()
    name = (name or "").strip()
    if category not in NURSING_TASK_CATEGORIES or not name:
        raise ValidationError("Choose a supported task category and enter a task type name.")
    existing = session.scalar(select(NursingTaskType).where(
        NursingTaskType.category == category, NursingTaskType.name.ilike(name)
    ))
    if existing:
        session.info["hms_duplicate_reused"] = True
        return existing
    item = NursingTaskType(category=category, name=name, created_by_user_id=admin.id)
    session.add(item)
    session.flush()
    log_audit(session, action="admin.nursing_task_type_created", actor_user_id=admin.id,
              entity_type="nursing_task_type", entity_id=item.id)
    return item


def list_task_types(session: Session, *, category: str | None = None, active_only: bool = True) -> list[NursingTaskType]:
    query = select(NursingTaskType)
    if category:
        query = query.where(NursingTaskType.category == category)
    if active_only:
        query = query.where(NursingTaskType.active.is_(True))
    return list(session.scalars(query.order_by(NursingTaskType.category, NursingTaskType.name)))


def set_task_type_active(session: Session, admin: User, task_type_id: int, active: bool) -> NursingTaskType:
    require_admin(admin)
    item = session.get(NursingTaskType, task_type_id)
    if item is None:
        raise ValidationError("Task type not found.")
    item.active = active
    session.flush()
    log_audit(session, action="admin.nursing_task_type_status", actor_user_id=admin.id,
              entity_type="nursing_task_type", entity_id=item.id, details={"active": active})
    return item


def create_nurse(session: Session, admin: User, email: str, full_name: str, password: str, department: str = "") -> Nurse:
    require_admin(admin)
    email = email.strip().lower()
    if "@" not in email or not full_name.strip():
        raise ValidationError("Enter a valid email and nurse name.")
    if session.scalar(select(User).where(User.email == email)):
        raise ValidationError("That email is already registered.")
    error = validate_password_strength(password)
    if error:
        raise ValidationError(error)
    user = User(email=email, password_hash=hash_password(password), role=Role.NURSE, account_status=AccountStatus.ACTIVE)
    session.add(user)
    session.flush()
    nurse = Nurse(user_id=user.id, full_name=full_name.strip(), department=department.strip() or None)
    session.add(nurse)
    session.flush()
    log_audit(session, action="admin.nurse_created", actor_user_id=admin.id, entity_type="nurse", entity_id=nurse.id)
    return nurse


def assign_patient(session: Session, actor: User, nurse_user_id: int, patient_id: int) -> NurseAssignment:
    require_user(session, actor.id)
    if actor.role not in {Role.ADMIN, Role.DOCTOR}:
        raise PermissionDenied("Only an administrator or doctor can assign nursing care.")
    nurse = session.get(User, nurse_user_id)
    patient = session.get(Patient, patient_id)
    if nurse is None or nurse.role != Role.NURSE or patient is None:
        raise ValidationError("Choose a valid nurse and patient.")
    if actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        relationship = session.scalar(select(DoctorPatientAccess).where(
            DoctorPatientAccess.doctor_id == doctor.id,
            DoctorPatientAccess.patient_id == patient_id,
            DoctorPatientAccess.active.is_(True),
        ))
        if relationship is None:
            raise PermissionDenied("You can assign care only for a patient in your active care relationship.")
    assignment = session.scalar(select(NurseAssignment).where(
        NurseAssignment.nurse_user_id == nurse_user_id, NurseAssignment.patient_id == patient_id
    ))
    if assignment is None:
        assignment = NurseAssignment(nurse_user_id=nurse_user_id, patient_id=patient_id, assigned_by_user_id=actor.id)
        session.add(assignment)
    else:
        assignment.active = True
    session.flush()
    log_audit(session, action="nursing.patient_assigned", actor_user_id=actor.id, entity_type="nurse_assignment", entity_id=assignment.id)
    send_notification(
        session, recipient_user_id=nurse_user_id, title="Patient assigned to your shift",
        message="A patient assignment was added. Open My shift to review assigned patients.",
        category=NotificationCategory.NURSING_TASK, entity_type="nurse_assignment", entity_id=assignment.id,
        dedupe_key=f"nurse-assignment-{assignment.id}",
    )
    return assignment


def assign_nurse_to_doctor(session: Session, admin: User, doctor_id: int,
                           nurse_user_id: int) -> DoctorNurseAssignment:
    require_admin(admin)
    doctor = session.get(Doctor, doctor_id)
    nurse = session.get(User, nurse_user_id)
    if not doctor or doctor.approval_status.value != "approved":
        raise ValidationError("Choose an approved doctor.")
    if not nurse or nurse.role != Role.NURSE or nurse.account_status != AccountStatus.ACTIVE:
        raise ValidationError("Choose an active nurse account.")
    row = session.scalar(select(DoctorNurseAssignment).where(
        DoctorNurseAssignment.doctor_id == doctor_id,
        DoctorNurseAssignment.nurse_user_id == nurse_user_id,
    ))
    if row is None:
        row = DoctorNurseAssignment(doctor_id=doctor_id, nurse_user_id=nurse_user_id,
                                    assigned_by_user_id=admin.id, active=True)
        session.add(row)
    else:
        if row.active:
            return row
        row.active = True
        row.assigned_by_user_id = admin.id
    session.flush()
    log_audit(session, action="nursing.doctor_queue_assignment_added", actor_user_id=admin.id,
              entity_type="doctor_nurse_assignment", entity_id=row.id,
              details={"doctor_id": doctor_id, "nurse_user_id": nurse_user_id})
    return row


def set_nurse_doctor_assignment_active(session: Session, admin: User,
                                       assignment_id: int, active: bool) -> DoctorNurseAssignment:
    require_admin(admin)
    row = session.get(DoctorNurseAssignment, assignment_id)
    if row is None:
        raise ValidationError("Doctor-nurse queue assignment not found.")
    row.active = bool(active)
    session.flush()
    log_audit(session, action="nursing.doctor_queue_assignment_status", actor_user_id=admin.id,
              entity_type="doctor_nurse_assignment", entity_id=row.id,
              details={"active": row.active})
    return row


def create_task(session: Session, actor: User, nurse_user_id: int, patient_id: int, title: str, instructions: str = "", priority: str = "normal", due_at: datetime | None = None, *, category: str = "general_nursing", task_type_id: int | None = None, ordering_doctor_id: int | None = None) -> NursingTask:
    require_user(session, actor.id)
    if actor.role not in {Role.ADMIN, Role.DOCTOR}:
        raise PermissionDenied("Only an administrator or doctor can create nursing tasks.")
    title = title.strip()
    assignment = session.scalar(select(NurseAssignment).where(
        NurseAssignment.nurse_user_id == nurse_user_id, NurseAssignment.patient_id == patient_id, NurseAssignment.active.is_(True)
    ))
    if not title or assignment is None:
        raise ValidationError("Assign the nurse to this patient first and enter a task title.")
    if priority not in {"low", "normal", "high", "critical"}:
        raise ValidationError("Choose a valid nursing task priority.")
    category = (category or "").strip().lower()
    if category not in NURSING_TASK_CATEGORIES:
        raise ValidationError("Choose a supported nursing task category.")
    task_type = session.get(NursingTaskType, task_type_id) if task_type_id else None
    if task_type_id and (task_type is None or not task_type.active or task_type.category != category):
        raise ValidationError("Choose an active task type in the selected category.")
    if due_at is not None and due_at.utcoffset() is not None:
        raise ValidationError("Task due time must use the app's local naive datetime format.")
    if actor.role == Role.DOCTOR:
        doctor = require_approved_doctor(session, actor)
        if ordering_doctor_id is not None and ordering_doctor_id != doctor.id:
            raise PermissionDenied("A doctor can only place tasks under their own identity.")
        ordering_doctor_id = doctor.id
        relationship = session.scalar(select(DoctorPatientAccess).where(
            DoctorPatientAccess.doctor_id == doctor.id,
            DoctorPatientAccess.patient_id == patient_id,
            DoctorPatientAccess.active.is_(True),
        ))
        if relationship is None:
            raise PermissionDenied("You can create tasks only for a patient in your active care relationship.")
        if session.scalar(select(DoctorNurseAssignment.id).where(
            DoctorNurseAssignment.doctor_id == doctor.id,
            DoctorNurseAssignment.nurse_user_id == nurse_user_id,
            DoctorNurseAssignment.active.is_(True),
        )) is None:
            raise PermissionDenied("The nurse must be actively assigned to your doctor queue.")
    elif ordering_doctor_id is not None:
        from hms.models import Doctor
        doctor = session.get(Doctor, ordering_doctor_id)
        relationship = session.scalar(select(DoctorPatientAccess).where(
            DoctorPatientAccess.doctor_id == ordering_doctor_id,
            DoctorPatientAccess.patient_id == patient_id,
            DoctorPatientAccess.active.is_(True),
        ))
        if doctor is None or doctor.approval_status.value != "approved" or relationship is None:
            raise PermissionDenied("Select an approved doctor with an active care relationship to this patient.")
        if session.scalar(select(DoctorNurseAssignment.id).where(
            DoctorNurseAssignment.doctor_id == ordering_doctor_id,
            DoctorNurseAssignment.nurse_user_id == nurse_user_id,
            DoctorNurseAssignment.active.is_(True),
        )) is None:
            raise PermissionDenied("Assign the nurse to the ordering doctor's queue before creating this task.")
    task = NursingTask(patient_id=patient_id, nurse_user_id=nurse_user_id, created_by_user_id=actor.id,
                       title=title, instructions=instructions.strip() or None, priority=priority,
                       due_at=due_at, category=category, task_type_id=task_type.id if task_type else None,
                       ordering_doctor_id=ordering_doctor_id)
    session.add(task)
    session.flush()
    log_audit(session, action="nursing.task_created", actor_user_id=actor.id, entity_type="nursing_task", entity_id=task.id)
    send_notification(
        session, recipient_user_id=nurse_user_id, title="New nursing task assigned",
        message="A task was assigned. Open My shift to review its details and due time.",
        category=NotificationCategory.NURSING_TASK, entity_type="nursing_task", entity_id=task.id,
        dedupe_key=f"nursing-task-assigned-{task.id}",
    )
    return task


def update_task(session: Session, nurse: User, task_id: int, status: str, outcome: str = "") -> NursingTask:
    require_user(session, nurse.id)
    if nurse.role != Role.NURSE:
        raise PermissionDenied("Only the assigned nurse can update this task.")
    if nurse.account_status != AccountStatus.ACTIVE:
        raise PermissionDenied("Nurse account is not active.")
    task = session.get(NursingTask, task_id)
    if task is None or task.nurse_user_id != nurse.id:
        raise PermissionDenied("Task not found or not assigned to you.")
    transitions = {
        "pending": {"accepted", "in_progress", "completed", "delayed", "cancelled"},
        "accepted": {"in_progress", "completed", "delayed", "cancelled"},
        "in_progress": {"completed", "delayed", "cancelled"},
        "delayed": {"accepted", "in_progress", "completed", "cancelled"},
        "completed": set(),
        "cancelled": set(),
    }
    if status not in transitions.get(task.status, set()) or status in {"delayed", "cancelled"} and not outcome.strip():
        raise ValidationError("Choose a valid status and give a reason for delays or cancellation.")
    task.status, task.outcome, task.updated_at = status, outcome.strip() or None, datetime.utcnow()
    log_audit(session, action="nursing.task_updated", actor_user_id=nurse.id, entity_type="nursing_task", entity_id=task.id)
    session.flush()
    if task.ordering_doctor_id:
        from hms.models import Doctor
        doctor = session.get(Doctor, task.ordering_doctor_id)
        if doctor:
            send_notification(
                session, recipient_user_id=doctor.user_id, title="Nursing task updated",
                message=f"Task #{task.id} status is now {status.replace('_', ' ')}.",
                category=NotificationCategory.NURSING_TASK, entity_type="nursing_task", entity_id=task.id,
                dedupe_key=None,
            )
    return task
