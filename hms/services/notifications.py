from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hms.audit import log_audit
from hms.errors import PermissionDenied, ValidationError
from hms.models import (
    Notification,
    NotificationCategory,
    NotificationChannel,
    User,
    NursingTask,
)

logger = logging.getLogger("hms.notifications")


def send_notification(
    session: Session,
    *,
    recipient_user_id: int,
    title: str,
    message: str,
    category: NotificationCategory = NotificationCategory.SYSTEM,
    channels: list[NotificationChannel] | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    dedupe_key: str | None = None,
) -> list[Notification]:
    user = session.get(User, recipient_user_id)
    if not user:
        raise ValidationError("Recipient user not found.")

    channels = channels or [NotificationChannel.IN_APP]
    if dedupe_key:
        existing = session.scalar(select(Notification).where(
            Notification.recipient_user_id == recipient_user_id,
            Notification.dedupe_key == dedupe_key,
        ))
        if existing:
            return [existing]
    created: list[Notification] = []

    for channel in channels:
        notif = Notification(
            recipient_user_id=recipient_user_id,
            title=title,
            message=message,
            category=category,
            channel=channel,
            is_read=False,
            dispatch_status="delivered" if channel == NotificationChannel.IN_APP else "sent",
            entity_type=entity_type, entity_id=entity_id, dedupe_key=dedupe_key,
        )
        session.add(notif)
        created.append(notif)

        if channel == NotificationChannel.SMS:
            logger.info("Mock SMS sent to user %s: %s - %s", user.email, title, message)
        elif channel == NotificationChannel.EMAIL:
            logger.info("Mock Email dispatched to %s: %s", user.email, title)

    session.flush()
    log_audit(
        session,
        action="notification.sent",
        actor_user_id=None,
        entity_type="user",
        entity_id=recipient_user_id,
        details={"title": title, "category": category.value, "channels": [c.value for c in channels]},
    )
    return created


def notify_nurse_task_deadlines(session: Session, nurse: User, *, now: datetime | None = None) -> None:
    if nurse.role.value != "nurse":
        raise PermissionDenied("Only nurses can receive nursing task reminders.")
    now = now or datetime.now()
    tasks = list(session.scalars(select(NursingTask).where(
        NursingTask.nurse_user_id == nurse.id,
        NursingTask.due_at.is_not(None),
        NursingTask.status.notin_(["completed", "cancelled"]),
    )))
    for task in tasks:
        if task.due_at < now:
            title, suffix = "Overdue nursing task", "overdue"
        elif task.due_at <= now + timedelta(hours=1):
            title, suffix = "Nursing task due soon", "due-soon"
        else:
            continue
        send_notification(
            session, recipient_user_id=nurse.id, title=title,
            message=f"Task #{task.id} is {suffix}. Open My shift for task details.",
            category=NotificationCategory.NURSING_TASK, entity_type="nursing_task", entity_id=task.id,
            dedupe_key=f"nursing-task-{suffix}-{task.id}",
        )


def list_notifications(
    session: Session,
    user: User,
    *,
    unread_only: bool = False,
    limit: int = 50,
) -> list[Notification]:
    query = (
        select(Notification)
        .where(Notification.recipient_user_id == user.id)
        .order_by(Notification.created_at.desc())
    )
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    return list(session.scalars(query.limit(limit)))


def unread_notification_count(session: Session, user: User) -> int:
    return session.scalar(
        select(func.count(Notification.id)).where(
            Notification.recipient_user_id == user.id,
            Notification.is_read.is_(False),
        )
    ) or 0


def mark_notification_read(session: Session, user: User, notification_id: int) -> None:
    notif = session.get(Notification, notification_id)
    if not notif or notif.recipient_user_id != user.id:
        raise PermissionDenied("Notification not found or access denied.")
    notif.is_read = True
    notif.read_at = datetime.utcnow()
    session.flush()


def mark_all_read(session: Session, user: User) -> None:
    unread = list(
        session.scalars(
            select(Notification).where(
                Notification.recipient_user_id == user.id,
                Notification.is_read.is_(False),
            )
        )
    )
    now = datetime.utcnow()
    for n in unread:
        n.is_read = True
        n.read_at = now
    session.flush()
