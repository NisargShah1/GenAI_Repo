from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.db.models import EmailMessage, EmailPrediction, FeedbackRecord, FeedbackRevision

ALLOWED_CATEGORIES = {
    "ACTION_REQUIRED", "INFORMATIONAL", "MEETING", "APPROVAL", "FOLLOW_UP",
    "FINANCIAL", "PERSONAL", "PROMOTIONAL", "SECURITY", "SPAM",
    "action_required", "approval", "technical", "meeting", "escalation",
    "followup", "information", "notification", "personal", "marketing", "spam", "other",
}
ALLOWED_PRIORITIES = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}


def get_review_queue(db: Session, limit: int = 50, offset: int = 0) -> list[dict]:
    """Return emails that have predictions but no APPROVED feedback yet."""
    emails = db.query(EmailMessage).order_by(EmailMessage.received_at.desc()).all()
    items = []
    for em in emails:
        fb = db.query(FeedbackRecord).filter_by(email_id=em.id).order_by(FeedbackRecord.id.desc()).first()
        if fb and fb.review_status == "APPROVED":
            continue
        pred = (
            db.query(EmailPrediction)
            .filter_by(message_id=em.gmail_message_id)
            .order_by(EmailPrediction.id.desc())
            .first()
        )
        if not pred:
            continue
        items.append({
            "email_id": em.id,
            "gmail_message_id": em.gmail_message_id,
            "sender": em.sender,
            "subject": em.subject,
            "received_at": em.received_at.isoformat() if em.received_at else None,
            "prediction_id": pred.id,
            "predicted_category": pred.category,
            "predicted_priority": pred.priority,
            "predicted_action": pred.action,
            "confidence": pred.confidence,
            "review_status": fb.review_status if fb else "PENDING_REVIEW",
            "feedback_id": fb.id if fb else None,
        })
    return items[offset : offset + limit]


def _append_revision(db: Session, fb: FeedbackRecord, prev_json: dict | None, new_json: dict | None, reason: str | None):
    last = (
        db.query(FeedbackRevision)
        .filter_by(feedback_id=fb.id)
        .order_by(FeedbackRevision.revision_number.desc())
        .first()
    )
    rev_num = (last.revision_number + 1) if last else 1
    rev = FeedbackRevision(
        feedback_id=fb.id,
        revision_number=rev_num,
        previous_json=prev_json,
        new_json=new_json,
        change_reason=reason,
    )
    db.add(rev)
    db.commit()


def submit_feedback(
    db: Session,
    email_row: EmailMessage,
    *,
    target: dict,
    source: str = "CORRECTED",
    review_status: str = "DRAFT",
    reason: str | None = None,
) -> FeedbackRecord:
    """Save or update human feedback with append-only revision history. Never triggers training."""
    pred = (
        db.query(EmailPrediction)
        .filter_by(message_id=email_row.gmail_message_id)
        .order_by(EmailPrediction.id.desc())
        .first()
    )
    fb = db.query(FeedbackRecord).filter_by(email_id=email_row.id).order_by(FeedbackRecord.id.desc()).first()
    prev_json = dict(fb.corrected_json) if (fb and fb.corrected_json) else None

    changed_fields = []
    if pred:
        if target.get("category") and target.get("category") != pred.category:
            changed_fields.append("category")
        if target.get("priority") is not None and target.get("priority") != pred.priority:
            changed_fields.append("priority")
        if target.get("action_description") and target.get("action_description") != pred.action:
            changed_fields.append("action_description")

    eligible = review_status == "APPROVED"
    if not fb:
        fb = FeedbackRecord(
            email_id=email_row.id,
            prediction_id=pred.id if pred else None,
            source=source,
            review_status=review_status,
            corrected_json=target,
            changed_fields_json=changed_fields,
            reason=reason,
            eligible_for_training=eligible,
        )
        db.add(fb)
        db.commit()
    else:
        fb.source = source
        fb.review_status = review_status
        fb.corrected_json = target
        fb.changed_fields_json = changed_fields
        fb.reason = reason
        fb.eligible_for_training = eligible
        fb.updated_at = datetime.now(timezone.utc)
        db.commit()

    _append_revision(db, fb, prev_json, target, reason)
    return fb


def approve_feedback(db: Session, fb: FeedbackRecord, reason: str | None = None) -> FeedbackRecord:
    prev = dict(fb.corrected_json) if fb.corrected_json else None
    fb.review_status = "APPROVED"
    fb.eligible_for_training = True
    fb.exclusion_reason = None
    fb.updated_at = datetime.now(timezone.utc)
    db.commit()
    _append_revision(db, fb, prev, prev, reason or "Approved for training dataset")
    return fb


def exclude_feedback(db: Session, fb: FeedbackRecord, reason: str) -> FeedbackRecord:
    prev = dict(fb.corrected_json) if fb.corrected_json else None
    fb.review_status = "REJECTED"
    fb.eligible_for_training = False
    fb.exclusion_reason = reason
    fb.updated_at = datetime.now(timezone.utc)
    db.commit()
    _append_revision(db, fb, prev, prev, f"Excluded: {reason}")
    return fb
