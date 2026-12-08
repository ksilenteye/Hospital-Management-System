from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from hms.audit import log_access, log_audit
from hms.config import Settings
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    AIAnalysis, AIDoctorReview, AIModelRegistry, AIPrediction,
    DiagnosticBooking, DiagnosticResult, DiagnosticResultVersion, DoctorPatientAccess,
    Patient, User,
)
from hms.services.auth import require_approved_doctor, require_patient
from hms.services.diagnostics import _doctor_for_result
from hms.files import store_file
from hms.ml import inference


REVIEW_STATUSES = {
    "Pending Review", "Reviewed", "Disagrees with AI", "Requires Further Investigation",
}
AGREEMENTS = {"agrees", "disagrees", "uncertain"}
LIMITATION = (
    "Academic decision-support prototype only. Model outputs are not clinically validated, "
    "are not confirmed diagnoses, and must not independently determine treatment."
)


def compatible_models(session: Session, service, result) -> list[AIModelRegistry]:
    if service.service_type == "imaging":
        label = f"{service.code} {service.name}".lower()
        if not result.image_path:
            return []
        if "brain" in label or "mri" in label:
            keys = {"brain_tumor_effnetb0"}
        elif any(word in label for word in ("chest", "lung", "x-ray", "xray")):
            keys = {"lung_resnet50", "lung_efficientnetv2_l"}
        else:
            return []
    elif service.service_type == "laboratory":
        label = f"{service.code} {service.name}".lower()
        if "diabet" not in label or not result.readings or "diabetes_features" not in result.readings:
            return []
        keys = {"diabetes_hist_gradient_boosting_default", "diabetes_f2_optimized"}
    else:
        return []
    rows = list(session.scalars(select(AIModelRegistry).where(
        AIModelRegistry.model_key.in_(keys), AIModelRegistry.active.is_(True))))
    expected_type = "image" if service.service_type == "imaging" else "tabular"
    ready = []
    for model in rows:
        if (model.input_type != expected_type or not model.preprocessing_version
                or not model.class_labels):
            continue
        available, _ = inference.model_artifact_status(model)
        if available:
            ready.append(model)
    return ready


def candidate_models(session: Session, service) -> list[AIModelRegistry]:
    if service.service_type == "imaging":
        label = f"{service.code} {service.name}".lower()
        keys = ({"brain_tumor_effnetb0"} if ("brain" in label or "mri" in label)
                else {"lung_resnet50", "lung_efficientnetv2_l"} if any(
                    word in label for word in ("chest", "lung", "x-ray", "xray")) else set())
    elif service.service_type == "laboratory" and "diabet" in f"{service.code} {service.name}".lower():
        keys = {"diabetes_hist_gradient_boosting_default", "diabetes_f2_optimized"}
    else:
        keys = set()
    return list(session.scalars(select(AIModelRegistry).where(
        AIModelRegistry.model_key.in_(keys)).order_by(AIModelRegistry.name)))


def _current_version(session: Session, result: DiagnosticResult, user: User) -> DiagnosticResultVersion:
    row = session.scalar(select(DiagnosticResultVersion).where(
        DiagnosticResultVersion.result_id == result.id
    ).order_by(DiagnosticResultVersion.version_number.desc()))
    if row:
        return row
    # Existing pre-v14 result: materialize a frozen snapshot without claiming who
    # originally entered it. This is deliberately marked as a legacy snapshot.
    row = DiagnosticResultVersion(
        result_id=result.id, version_number=1, result_text=result.result_text,
        result_type=result.result_type or "text", test_date=result.test_date,
        image_path=result.image_path, readings=result.readings,
        edited_by_user_id=user.id,
        edit_note="Legacy record snapshot created before first AI analysis; original editor history was not available.",
    )
    session.add(row)
    session.flush()
    return row


def run_analysis(
    session: Session,
    settings: Settings,
    user: User,
    result_id: int,
    model_key: str,
    *,
    predictor=None,
) -> tuple[AIAnalysis, AIPrediction]:
    doctor = require_approved_doctor(session, user)
    result = session.get(DiagnosticResult, result_id)
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    from hms.models import DiagnosticService
    service = session.get(DiagnosticService, booking.service_id) if booking else None
    if not result or not booking or not service:
        raise ValidationError("Diagnostic result not found.")
    if booking.status not in {"result_uploaded", "completed"}:
        raise ValidationError("AI analysis is available only for a completed diagnostic result.")
    _doctor_for_result(session, user, booking)
    model = session.scalar(select(AIModelRegistry).where(AIModelRegistry.model_key == model_key))
    if not model or model not in compatible_models(session, service, result):
        raise PermissionDenied("This model is not available for the selected authorized result.")
    if model.model_key == "brain_tumor_effnetb0":
        from hms.services.diagnostics import read_result_image
        from hms.ml.inference import assess_brain_mri_image
        image_bytes = read_result_image(session, settings, user, result.id)
        accepted, message = assess_brain_mri_image(image_bytes)
        if not accepted:
            raise ValidationError(message)
    elif model.model_key in {"lung_resnet50", "lung_efficientnetv2_l"}:
        from hms.services.diagnostics import read_result_image
        from hms.ml.inference import assess_lung_xray_image
        image_bytes = read_result_image(session, settings, user, result.id)
        accepted, message = assess_lung_xray_image(image_bytes)
        if not accepted:
            raise ValidationError(message)

    duplicate = session.scalar(select(AIAnalysis.id).where(
        AIAnalysis.diagnostic_result_id == result.id,
        AIAnalysis.doctor_id == doctor.id,
        AIAnalysis.model_id == model.id,
        AIAnalysis.status == "running",
    ))
    if duplicate:
        raise ValidationError("An identical analysis request is already running.")

    version = _current_version(session, result, user)
    analysis = AIAnalysis(
        patient_id=booking.patient_id, diagnostic_result_id=result.id,
        result_version_id=version.id, doctor_id=doctor.id, model_id=model.id,
        status="running", input_metadata={"result_type": result.result_type,
                                          "preprocessing_version": model.preprocessing_version,
                                          "model_key": model.model_key,
                                          "model_version": model.version,
                                          "architecture": model.architecture,
                                          "class_labels": list(model.class_labels)},
    )
    try:
        with session.begin_nested():
            session.add(analysis)
            session.flush()
    except IntegrityError as exc:
        raise ValidationError("An identical analysis request is already running.") from exc
    log_access(session, actor_user_id=user.id, action="ai.analysis_requested",
               patient_id=booking.patient_id, doctor_id=doctor.id,
               details={"diagnostic_result_id": result.id, "model_key": model.model_key})
    log_audit(session, action="ai.analysis_started", actor_user_id=user.id,
              entity_type="ai_analysis", entity_id=analysis.id,
              details={"result_id": result.id, "model_key": model.model_key})
    session.flush()
    try:
        # Recheck relationship, explicit patient permission, sensitivity grant,
        # result status and model activation immediately before reading/inference.
        _doctor_for_result(session, user, booking)
        if predictor is None:
            predictor = inference.predict
        kwargs = {}
        if model.input_type == "image":
            from hms.services.diagnostics import read_result_image
            kwargs["image_bytes"] = read_result_image(session, settings, user, result.id)
        else:
            features = (result.readings or {}).get("diabetes_features")
            kwargs["diabetes_features"] = features
            analysis.input_metadata = {
                **analysis.input_metadata,
                "feature_values": features,
            }
        output = predictor(model, **kwargs)
        explanation = inference.explain_prediction(model, output)
        heatmap_path = None
        heatmap_png = output.get("heatmap_png")
        if heatmap_png:
            heatmap_path, _, _ = store_file(
                settings, booking.patient_id, f"ai-heatmap-{analysis.id}.png", heatmap_png,
            )
        prediction = AIPrediction(
            analysis_id=analysis.id, predicted_class=output["predicted_class"],
            score=output.get("score"), class_scores=output.get("class_scores"),
            feature_contributions=output.get("feature_contributions"),
            explanation_metadata={**(output.get("explanation_metadata") or {}),
                                  "text": explanation, "limitations": LIMITATION},
            model_output_metadata=output.get("model_output_metadata") or {},
            heatmap_path=str(heatmap_path) if heatmap_path else None,
        )
        session.add(prediction)
        analysis.status = "completed"
        analysis.completed_at = datetime.utcnow()
        session.flush()
        log_audit(session, action="ai.analysis_completed", actor_user_id=user.id,
                  entity_type="ai_analysis", entity_id=analysis.id,
                  details={"model_key": model.model_key, "model_version": model.version})
        return analysis, prediction
    except SQLAlchemyError as exc:
        session.rollback()
        raise ValidationError("Database failure stopped the analysis. The diagnostic result was not changed.") from exc
    except Exception as exc:
        analysis.status = "failed"
        analysis.completed_at = datetime.utcnow()
        analysis.error_details = type(exc).__name__
        log_audit(session, action="ai.analysis_failed", actor_user_id=user.id,
                  entity_type="ai_analysis", entity_id=analysis.id,
                  details={"error_type": type(exc).__name__, "model_key": model.model_key})
        session.flush()
        if isinstance(exc, ValidationError):
            raise
        raise ValidationError(f"AI analysis failed ({type(exc).__name__}). The diagnostic result was not changed.") from exc


def read_prediction_heatmap(session: Session, settings: Settings, user: User, analysis_id: int) -> bytes:
    doctor = require_approved_doctor(session, user)
    analysis = session.get(AIAnalysis, analysis_id)
    prediction = session.scalar(select(AIPrediction).where(AIPrediction.analysis_id == analysis_id))
    result = session.get(DiagnosticResult, analysis.diagnostic_result_id) if analysis else None
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    if not analysis or analysis.doctor_id != doctor.id or not prediction or not prediction.heatmap_path or not booking:
        raise PermissionDenied("Image explanation is not available for this analysis.")
    _doctor_for_result(session, user, booking)
    path = Path(prediction.heatmap_path).resolve()
    root = settings.upload_dir.resolve()
    if root not in path.parents or not path.is_file():
        raise ValidationError("Stored image explanation could not be found.")
    from hms.audit import log_access
    log_access(session, actor_user_id=user.id, action="ai.heatmap_accessed",
               patient_id=booking.patient_id, doctor_id=doctor.id,
               details={"analysis_id": analysis.id})
    return path.read_bytes()


def doctor_analysis_history(session: Session, user: User) -> list[tuple[AIAnalysis, AIPrediction, AIModelRegistry, DiagnosticResult]]:
    doctor = require_approved_doctor(session, user)
    analyses = list(session.scalars(select(AIAnalysis).where(
        AIAnalysis.doctor_id == doctor.id, AIAnalysis.status == "completed"
    ).order_by(AIAnalysis.started_at.desc())))
    visible = []
    for analysis in analyses:
        result = session.get(DiagnosticResult, analysis.diagnostic_result_id)
        booking = session.get(DiagnosticBooking, result.booking_id) if result else None
        if not result or not booking:
            continue
        try:
            _doctor_for_result(session, user, booking)
        except PermissionDenied:
            continue
        prediction = session.scalar(select(AIPrediction).where(AIPrediction.analysis_id == analysis.id))
        model = session.get(AIModelRegistry, analysis.model_id)
        if prediction and model:
            visible.append((analysis, prediction, model, result))
    return visible


def patient_visible_assessments(session: Session, user: User) -> list[tuple[AIDoctorReview, DiagnosticResult]]:
    """Return only the doctor's finalized clinical assessment, never AI output."""
    patient = require_patient(session, user)
    rows = session.execute(
        select(AIDoctorReview, DiagnosticResult)
        .join(AIAnalysis, AIAnalysis.id == AIDoctorReview.analysis_id)
        .join(DiagnosticResult, DiagnosticResult.id == AIAnalysis.diagnostic_result_id)
        .where(AIAnalysis.patient_id == patient.id, AIAnalysis.status == "completed",
               AIDoctorReview.review_status == "Reviewed")
        .order_by(AIDoctorReview.reviewed_at.desc())
    )
    return list(rows)


def save_doctor_review(session: Session, user: User, analysis_id: int, *,
                       review_status: str, agreement: str, interpretation: str,
                       additional_observations: str = "", clinical_assessment: str) -> AIDoctorReview:
    doctor = require_approved_doctor(session, user)
    analysis = session.get(AIAnalysis, analysis_id)
    result = session.get(DiagnosticResult, analysis.diagnostic_result_id) if analysis else None
    booking = session.get(DiagnosticBooking, result.booking_id) if result else None
    if not analysis or analysis.doctor_id != doctor.id or analysis.status != "completed" or not booking:
        raise PermissionDenied("Completed analysis not found for this doctor.")
    _doctor_for_result(session, user, booking)
    if review_status not in REVIEW_STATUSES or agreement not in AGREEMENTS:
        raise ValidationError("Choose a supported review status and agreement value.")
    if not interpretation.strip() or not clinical_assessment.strip():
        raise ValidationError("Doctor interpretation and clinical assessment are required.")
    review = session.scalar(select(AIDoctorReview).where(
        AIDoctorReview.analysis_id == analysis.id, AIDoctorReview.doctor_id == doctor.id))
    if review is None:
        review = AIDoctorReview(analysis_id=analysis.id, doctor_id=doctor.id,
                                review_status=review_status, agreement=agreement,
                                interpretation=interpretation.strip(),
                                additional_observations=additional_observations.strip() or None,
                                clinical_assessment=clinical_assessment.strip())
        session.add(review)
    else:
        review.review_status = review_status
        review.agreement = agreement
        review.interpretation = interpretation.strip()
        review.additional_observations = additional_observations.strip() or None
        review.clinical_assessment = clinical_assessment.strip()
        review.reviewed_at = datetime.utcnow()
    log_access(session, actor_user_id=user.id, action="ai.doctor_reviewed",
               patient_id=analysis.patient_id, doctor_id=doctor.id,
               details={"analysis_id": analysis.id, "review_status": review_status})
    log_audit(session, action="ai.doctor_reviewed", actor_user_id=user.id,
              entity_type="ai_doctor_review", entity_id=review.id,
              details={"analysis_id": analysis.id, "review_status": review_status})
    session.flush()
    return review
