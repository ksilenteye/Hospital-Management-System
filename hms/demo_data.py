"""Create a clearly synthetic, repeatable dataset for local HMS demonstrations.

Run with ``python -m hms.demo_data``. This adds records to the configured local
database and never deletes non-demo records. Demo account passwords are reset
to the supplied or newly generated password each time the command is run.
"""
from __future__ import annotations

import argparse
import secrets
import string
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from hms.config import load_settings
from hms.db import create_engine_from_settings, init_db
from hms.models import (
    AccountStatus, Admission, Appointment, Bed, DiagnosticBooking,
    DiagnosticResult, DiagnosticService, DiagnosticSlot, Doctor, DoctorAttendance,
    DoctorAvailability, DoctorPatientAccess, DoctorSchedule, DoctorSpecialization,
    DoctorWorkplace, FacilityRoom, FacilityStatus, FacilityType, HealthcareFacility,
    Nurse, NursingTask, NursingTaskType, ObservationAccessGrant, ObservationSource,
    ObservationType, Patient, PatientObservation, Role, Specialization, User, Ward,
)
from hms.security import hash_password
from hms.services import diagnostics, nursing, operations
from hms.services.accounts import review_patient_identity
from hms.services.auth import bootstrap_admin, register_doctor, register_patient, review_doctor
from hms.services.directory import (
    add_department, add_schedule, affiliate_doctor,
    check_in, create_facility, set_manual_availability,
)
from hms.services.health import record_observation
from hms.services.appointments import book_appointment


DEMO_PREFIX = "DEMO SEED: synthetic training data; not real patient information"


def _password() -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    while True:
        value = "Demo!" + "".join(secrets.choice(alphabet) for _ in range(18))
        if (any(c.islower() for c in value) and any(c.isupper() for c in value)
                and any(c.isdigit() for c in value) and any(c in "!@#$%" for c in value)):
            return value


def _user(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == email))


def _set_demo_login(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.account_status = AccountStatus.ACTIVE
    user.session_version += 1


def _ensure_admin(session: Session, password: str) -> tuple[User, bool]:
    admin = session.scalar(select(User).where(User.role == Role.ADMIN,
                                              User.account_status == AccountStatus.ACTIVE))
    if admin:
        return admin, False
    if session.scalar(select(User.id).where(User.role == Role.ADMIN)):
        raise RuntimeError("An administrator exists but is inactive. Activate it from the app before demo seeding.")
    return bootstrap_admin(session, "demo.admin@example.test", password), True


def _ensure_patient(session: Session, admin: User, email: str, name: str, password: str,
                    *, dob: date, sex: str, phone: str, blood_group: str) -> Patient:
    user = _user(session, email)
    if user and user.role != Role.PATIENT:
        raise RuntimeError(f"{email} is already used by a non-patient account.")
    if user is None:
        patient = register_patient(session, email=email, password=password, full_name=name, phone=phone)
        user = session.get(User, patient.user_id)
    else:
        _set_demo_login(user, password)
        patient = session.scalar(select(Patient).where(Patient.user_id == user.id))
        if patient is None:
            raise RuntimeError(f"Patient profile missing for {email}.")
    patient.full_name = name
    patient.date_of_birth = dob
    patient.sex = sex
    patient.phone = phone
    patient.address = "Synthetic demo address"
    patient.blood_group = blood_group
    patient.emergency_contact_name = "Demo Contact"
    patient.emergency_contact_phone = "000-000-0000"
    if patient.identity_status != "verified":
        review_patient_identity(session, admin, patient.id, "verified", DEMO_PREFIX)
    return patient


def _ensure_doctor(session: Session, admin: User, email: str, name: str, license_no: str,
                   department: str, password: str) -> Doctor:
    user = _user(session, email)
    if user and user.role != Role.DOCTOR:
        raise RuntimeError(f"{email} is already used by a non-doctor account.")
    if user is None:
        doctor = register_doctor(session, email=email, password=password, full_name=name,
                                 license_number=license_no, qualification="MBBS (synthetic demo)",
                                 phone="000-000-0000")
        review_doctor(session, admin, doctor.id, True, DEMO_PREFIX)
        user = session.get(User, doctor.user_id)
    else:
        _set_demo_login(user, password)
        doctor = session.scalar(select(Doctor).where(Doctor.user_id == user.id))
        if doctor is None:
            raise RuntimeError(f"Doctor profile missing for {email}.")
        if doctor.approval_status.value != "approved":
            review_doctor(session, admin, doctor.id, True, DEMO_PREFIX)
    doctor.full_name = name
    doctor.license_number = license_no
    doctor.qualification = "MBBS (synthetic demo)"
    doctor.department = department
    doctor.years_experience = 8
    doctor.minimum_appointments_per_hour = 1
    doctor.bio = "Synthetic demonstration account. Not a real clinician."
    return doctor


def _ensure_nurse(session: Session, admin: User, email: str, name: str,
                  department: str, password: str) -> Nurse:
    user = _user(session, email)
    if user and user.role != Role.NURSE:
        raise RuntimeError(f"{email} is already used by a non-nurse account.")
    if user is None:
        return nursing.create_nurse(session, admin, email, name, password, department)
    _set_demo_login(user, password)
    nurse = session.scalar(select(Nurse).where(Nurse.user_id == user.id))
    if nurse is None:
        raise RuntimeError(f"Nurse profile missing for {email}.")
    nurse.full_name = name
    nurse.department = department
    return nurse


def _future_weekday(days_ahead: int, hour: int = 10) -> datetime:
    target = datetime.now().replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=days_ahead)
    while target.weekday() >= 5 or target <= datetime.now():
        target += timedelta(days=1)
    return target


def _ensure_demo_observation(session: Session, nurse_user: User, patient: Patient, code: str,
                             at: datetime, value: float | None, unit: str | None,
                             payload: dict | None = None) -> PatientObservation:
    observation_type = session.scalar(select(ObservationType).where(ObservationType.code == code))
    row = session.scalar(select(PatientObservation).where(
        PatientObservation.patient_id == patient.id,
        PatientObservation.type_id == observation_type.id,
        PatientObservation.measurement_at == at,
        PatientObservation.author_user_id == nurse_user.id,
    ))
    if row is None:
        row = record_observation(session, nurse_user, patient_id=patient.id,
                                 type_code=code, measurement_at=at,
                                 value_numeric=value, unit=unit, payload=payload,
                                 source=ObservationSource.NURSE)
    return row


def seed_demo_data(session: Session, password: str) -> dict:
    admin, created_admin = _ensure_admin(session, password)

    facility_name = "DEMO — Amrita Teaching Hospital"
    facility = session.scalar(select(HealthcareFacility).where(HealthcareFacility.name == facility_name))
    if facility is None:
        facility = create_facility(session, admin, name=facility_name,
                                   facility_type=FacilityType.HOSPITAL,
                                   address="1 Synthetic Campus Road", city="Demo City", state="Demo State")
    else:
        facility.status = FacilityStatus.ACTIVE

    medicine = add_department(session, admin, facility.id, "DEMO — General Medicine")
    cardiology = add_department(session, admin, facility.id, "DEMO — Cardiology")

    doctor_specs = [
        ("demo.doctor1@example.test", "DEMO — Dr. Avery Patel", "DEMO-LIC-001", medicine),
        ("demo.doctor2@example.test", "DEMO — Dr. Samira Khan", "DEMO-LIC-002", cardiology),
    ]
    doctors = [_ensure_doctor(session, admin, email, name, license_no, dept.name, password)
               for email, name, license_no, dept in doctor_specs]

    spec_rows = []
    for code, name in (("demo_general_medicine", "DEMO — General Medicine"),
                       ("demo_cardiology", "DEMO — Cardiology")):
        row = session.scalar(select(Specialization).where(Specialization.code == code))
        if row is None:
            row = Specialization(code=code, name=name)
            session.add(row)
            session.flush()
        spec_rows.append(row)
    for doctor, spec in zip(doctors, spec_rows):
        if session.scalar(select(DoctorSpecialization.id).where(
                DoctorSpecialization.doctor_id == doctor.id,
                DoctorSpecialization.specialization_id == spec.id)) is None:
            session.add(DoctorSpecialization(doctor_id=doctor.id, specialization_id=spec.id))

    departments = [medicine, cardiology]
    workplaces = []
    for doctor, department in zip(doctors, departments):
        workplace = affiliate_doctor(session, user=admin, doctor_id=doctor.id,
                                     facility_id=facility.id, as_admin=True)
        workplace.department_id = department.id
        workplaces.append(workplace)
        for weekday in range(5):
            exists = session.scalar(select(DoctorSchedule.id).where(
                DoctorSchedule.doctor_id == doctor.id, DoctorSchedule.workplace_id == workplace.id,
                DoctorSchedule.weekday == weekday, DoctorSchedule.start_minute == 540,
                DoctorSchedule.end_minute == 1020))
            if exists is None:
                add_schedule(session, session.get(User, doctor.user_id), workplace.id,
                             weekday, 540, 1020, 30)
        if session.scalar(select(DoctorAttendance.id).where(
                DoctorAttendance.doctor_id == doctor.id,
                DoctorAttendance.workplace_id == workplace.id,
                DoctorAttendance.check_out_at.is_(None))) is None:
            check_in(session, session.get(User, doctor.user_id), workplace.id)
        availability = session.scalar(select(DoctorAvailability).where(
            DoctorAvailability.doctor_id == doctor.id,
            DoctorAvailability.workplace_id == workplace.id))
        if availability is None or not availability.is_available:
            set_manual_availability(session, session.get(User, doctor.user_id), workplace.id, True)

    rooms = []
    for name in ("DEMO — Consultation Room 1", "DEMO — Consultation Room 2", "DEMO — Treatment Room"):
        room = session.scalar(select(FacilityRoom).where(
            FacilityRoom.facility_id == facility.id, FacilityRoom.name == name))
        if room is None:
            room = FacilityRoom(facility_id=facility.id, name=name, active=True,
                                created_by_user_id=admin.id)
            session.add(room)
            session.flush()
        else:
            room.active = True
        rooms.append(room)

    ward_specs = [("DEMO — General Ward", ["DEMO-A-01", "DEMO-A-02", "DEMO-A-03"]),
                  ("DEMO — Cardiac Ward", ["DEMO-C-01", "DEMO-C-02"])]
    wards = []
    beds_by_name = {}
    for ward_name, bed_names in ward_specs:
        ward = session.scalar(select(Ward).where(Ward.facility_id == facility.id,
                                                 Ward.name == ward_name))
        if ward is None:
            ward = operations.add_ward(session, admin, facility.id, ward_name)
        else:
            ward.active = True
        wards.append(ward)
        for bed_name in bed_names:
            bed = session.scalar(select(Bed).where(Bed.ward_id == ward.id, Bed.name == bed_name))
            if bed is None:
                bed = operations.add_bed(session, admin, ward.id, bed_name)
            else:
                bed.active = True
            beds_by_name[bed_name] = bed

    patient_specs = [
        ("demo.patient1@example.test", "DEMO — Alex Morgan", date(1988, 4, 17), "Male", "000-100-0001", "O+"),
        ("demo.patient2@example.test", "DEMO — Priya Shah", date(1994, 9, 2), "Female", "000-100-0002", "A+"),
        ("demo.patient3@example.test", "DEMO — Noah Williams", date(1972, 1, 30), "Male", "000-100-0003", "B+"),
    ]
    patients = [_ensure_patient(session, admin, email, name, password,
                                dob=dob, sex=sex, phone=phone, blood_group=blood)
                for email, name, dob, sex, phone, blood in patient_specs]

    relationships = {}
    doctor_patient_map = [(doctors[0], patients[0]), (doctors[0], patients[1]),
                          (doctors[1], patients[2])]
    for doctor, patient in doctor_patient_map:
        relationship = session.scalar(select(DoctorPatientAccess).where(
            DoctorPatientAccess.doctor_id == doctor.id,
            DoctorPatientAccess.patient_id == patient.id,
            DoctorPatientAccess.active.is_(True)))
        if relationship is None:
            relationship = DoctorPatientAccess(doctor_id=doctor.id, patient_id=patient.id,
                                                active=True, allow_transfers=False)
            session.add(relationship)
            session.flush()
        relationships[(doctor.id, patient.id)] = relationship

    nurses = [
        _ensure_nurse(session, admin, "demo.nurse1@example.test", "DEMO — Nurse Taylor Reed",
                      "DEMO — General Medicine", password),
        _ensure_nurse(session, admin, "demo.nurse2@example.test", "DEMO — Nurse Jordan Ellis",
                      "DEMO — Cardiology", password),
    ]
    for nurse, patient in ((nurses[0], patients[0]), (nurses[0], patients[1]),
                           (nurses[1], patients[2])):
        nursing.assign_patient(session, admin, nurse.user_id, patient.id)
    for nurse, doctor in zip(nurses, doctors):
        nursing.assign_nurse_to_doctor(session, admin, doctor.id, nurse.user_id)

    now = datetime.now().replace(second=0, microsecond=0)
    vital_rows = []
    for patient, nurse, base in ((patients[0], nurses[0], 0),
                                 (patients[1], nurses[0], 1),
                                 (patients[2], nurses[1], 2)):
        for day_offset in (3, 2, 1):
            at = (now - timedelta(days=day_offset)).replace(hour=9, minute=15)
            vitals = [
                ("blood_pressure", None, "mmHg", {"systolic": 118 + base * 3 + day_offset,
                                                   "diastolic": 76 + base + day_offset}),
                ("heart_rate", 72 + base * 5 + day_offset, "bpm", None),
                ("temperature", 36.6 + (base * 0.1), "C", None),
                ("spo2", 97 - base, "%", None),
                ("glucose", 92 + base * 8 + day_offset, "mg/dL", {"kind": "fasting"}),
            ]
            for code, value, unit, payload in vitals:
                observation = _ensure_demo_observation(session, session.get(User, nurse.user_id),
                                                       patient, code, at, value, unit, payload)
                vital_rows.append(observation)
                for doctor in doctors:
                    relationship = relationships.get((doctor.id, patient.id))
                    if relationship is None:
                        continue
                    grant = session.scalar(select(ObservationAccessGrant).where(
                        ObservationAccessGrant.observation_id == observation.id,
                        ObservationAccessGrant.doctor_id == doctor.id,
                        ObservationAccessGrant.active.is_(True)))
                    if grant is None:
                        session.add(ObservationAccessGrant(
                            patient_id=patient.id, doctor_id=doctor.id,
                            observation_id=observation.id, relationship_id=relationship.id,
                            granted_by_user_id=patient.user_id, active=True,
                        ))

    room_by_doctor = {doctors[0].id: rooms[0], doctors[1].id: rooms[1]}
    appointment_specs = [(patients[0], doctors[0], 0), (patients[1], doctors[0], 1),
                         (patients[2], doctors[1], 0)]
    appointment_rows = []
    for patient, doctor, slot_index in appointment_specs:
        start_day = _future_weekday(1)
        starts_at = start_day.replace(hour=10 + slot_index // 2,
                                      minute=(slot_index % 2) * 30)
        reason = f"{DEMO_PREFIX}; routine follow-up"
        appointment = session.scalar(select(Appointment).where(
            Appointment.patient_id == patient.id, Appointment.doctor_id == doctor.id,
            Appointment.reason == reason).order_by(Appointment.starts_at.desc()))
        if appointment is None:
            appointment = book_appointment(
                session, session.get(User, patient.user_id), doctor.id, starts_at,
                "Follow-up consultation", reason,
            )
        if appointment.room_id is None:
            operations.assign_appointment_room(session, admin, appointment.id,
                                               room_by_doctor[doctor.id].id)
        appointment_rows.append(appointment)

    task_type = session.scalar(select(NursingTaskType).where(
        NursingTaskType.category == "observation",
        NursingTaskType.name == "DEMO — Routine vital signs"))
    if task_type is None:
        task_type = nursing.add_task_type(session, admin, "observation", "DEMO — Routine vital signs")
    task_specs = [(nurses[0], patients[0], doctors[0]), (nurses[0], patients[1], doctors[0]),
                  (nurses[1], patients[2], doctors[1])]
    for nurse, patient, doctor in task_specs:
        title = f"DEMO — Check vitals for {patient.full_name}"
        if session.scalar(select(NursingTask.id).where(NursingTask.title == title,
                                                        NursingTask.patient_id == patient.id)) is None:
            nursing.create_task(session, admin, nurse.user_id, patient.id, title,
                                "Synthetic training record: record blood pressure, pulse, temperature, and SpO2.",
                                priority="normal", due_at=now + timedelta(hours=4),
                                category="observation", task_type_id=task_type.id,
                                ordering_doctor_id=doctor.id)

    service_code = "DEMO-DIABETES-PANEL"
    service = session.scalar(select(DiagnosticService).where(DiagnosticService.code == service_code))
    if service is None:
        service = operations.create_diagnostic_service(session, admin, service_code,
            "DEMO — Diabetes blood panel", "laboratory", requires_referral=False)
    else:
        service.active = True
    diag_at = _future_weekday(3, 11)
    slot = session.scalar(select(DiagnosticSlot).where(
        DiagnosticSlot.service_id == service.id,
        DiagnosticSlot.starts_at >= diag_at.replace(hour=0, minute=0),
        DiagnosticSlot.starts_at < diag_at.replace(hour=0, minute=0) + timedelta(days=1)))
    if slot is None:
        slot = operations.create_diagnostic_slot(session, admin, service.id, diag_at, capacity=5)
    booking = session.scalar(select(DiagnosticBooking).where(
        DiagnosticBooking.patient_id == patients[0].id,
        DiagnosticBooking.service_id == service.id,
        DiagnosticBooking.slot_id == slot.id))
    if booking is None:
        booking = operations.book_diagnostic(session, session.get(User, patients[0].user_id), slot.id)
    if booking.status == "booked":
        diagnostics.update_booking_status(session, admin, booking.id, "checked_in")
    if booking.status == "checked_in":
        diagnostics.update_booking_status(session, admin, booking.id, "in_progress")
    if booking.status == "in_progress":
        diagnostics.update_booking_status(session, admin, booking.id, "completed")
    result = session.scalar(select(DiagnosticResult).where(DiagnosticResult.booking_id == booking.id))
    if result is None:
        result = diagnostics.save_result(
            session, load_settings(), admin, booking.id, test_date=date.today(),
            result_text=f"{DEMO_PREFIX}. Synthetic fasting panel for UI workflow demonstration.",
            readings={
                "hba1c": {"value": 5.7, "unit": "%"},
                "blood_glucose": {"value": 98.0, "unit": "mg/dL"},
                "diabetes_features": {
                    "age": 38, "gender": "Female", "bmi": 24.2, "HbA1c_level": 5.7,
                    "blood_glucose_level": 98.0, "hypertension": 0, "heart_disease": 0,
                    "smoking_history": "non-smoker",
                },
            },
        )
    from hms.models import DiagnosticResultAccessGrant
    grant = session.scalar(select(DiagnosticResultAccessGrant).where(
        DiagnosticResultAccessGrant.patient_id == patients[0].id,
        DiagnosticResultAccessGrant.doctor_id == doctors[0].id,
        DiagnosticResultAccessGrant.result_id == result.id,
        DiagnosticResultAccessGrant.revoked_at.is_(None)))
    if grant is None:
        grant = diagnostics.grant_result_access(session, session.get(User, patients[0].user_id),
                                                doctors[0].id, result.id, "Until revoked")
    if result.status == "pending_verification":
        operations.verify_diagnostic_result(session, session.get(User, doctors[0].user_id), result.id)
    result = session.get(DiagnosticResult, result.id)
    if result.status == "verified" and result.verified_by_user_id == doctors[0].user_id:
        operations.release_diagnostic_result(session, session.get(User, doctors[0].user_id), result.id)

    admission = session.scalar(select(Admission).where(
        Admission.patient_id == patients[2].id, Admission.status == "admitted"))
    if admission is None:
        admission = operations.admit_patient(session, admin, patients[2].id,
                                             beds_by_name["DEMO-C-01"].id,
                                             f"{DEMO_PREFIX}; observation and monitoring",
                                             treating_doctor_id=doctors[1].id)

    session.commit()
    return {
        "facility": facility, "doctors": doctors, "nurses": nurses, "patients": patients,
        "rooms": rooms, "wards": wards, "beds": list(beds_by_name.values()),
        "appointments": appointment_rows, "observations": vital_rows,
        "diagnostic_booking": booking, "diagnostic_result": result,
        "admission": admission, "admin_created": created_admin,
        "demo_grant": grant,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed synthetic HMS accounts and workflow records.")
    parser.add_argument("--password", help="Set the same password for demo accounts; otherwise generate one.")
    args = parser.parse_args()
    password = args.password or _password()
    settings = load_settings()
    engine = init_db(create_engine_from_settings(settings))
    with Session(engine, expire_on_commit=False) as session:
        result = seed_demo_data(session, password)
    print("Synthetic HMS demo data is ready. All sample people and observations are fictional.")
    if result["admin_created"]:
        print("Admin: demo.admin@example.test")
    else:
        print("Admin: sign in with your existing administrator account")
    print("Doctor accounts: demo.doctor1@example.test, demo.doctor2@example.test")
    print("Nurse accounts: demo.nurse1@example.test, demo.nurse2@example.test")
    print("Patient accounts: demo.patient1@example.test, demo.patient2@example.test, demo.patient3@example.test")
    print(f"Shared demo-only password: {password}")
    print(f"Facility: {result['facility'].name}")
    print(f"Created/available: {len(result['appointments'])} upcoming appointments, "
          f"{len(result['observations'])} synthetic vital readings, diagnostic result, admission, "
          f"{len(result['rooms'])} rooms, {len(result['wards'])} wards and {len(result['beds'])} beds.")
    print("To repeat the seed with the same login password, run python -m hms.demo_data --password <shared-password>.")


if __name__ == "__main__":
    main()
