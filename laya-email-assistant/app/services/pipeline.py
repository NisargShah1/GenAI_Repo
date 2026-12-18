from datetime import datetime, timezone
from app.config import settings
from app.db.models import EmailMessage, EmailPrediction
from app.laya.routing import predict_with_routing
from app.laya.questions import QUESTIONS
from app.laya.policy import normalize, apply_policy
from app.services.operations import (
    apply_calendar_with_tracking,
    apply_label_with_tracking,
    build_ai_state,
    record_history,
    sanitize_error,
)

def _thread_context(thread, current_id):
    msgs = thread.get("messages", [])
    snippets = []
    for m in msgs[-5:]:
        if m.get("id") == current_id:
            continue
        snippets.append((m.get("snippet") or "")[:500])
    return " | ".join(snippets)

def process_email(db, gmail, calendar, email, thread, trigger_source="AUTOMATIC"):
    email_row = db.query(EmailMessage).filter_by(gmail_message_id=email["message_id"]).first()
    if not email_row:
        email_row = EmailMessage(
            gmail_message_id=email["message_id"],
            gmail_thread_id=email["thread_id"],
            sender=email.get("sender"),
            subject=email.get("subject"),
            body=email.get("body"),
            received_at=email.get("received_at"),
        )
        db.add(email_row)
        db.commit()

    pre_start = datetime.now(timezone.utc)
    state = build_ai_state(
        email.get("subject"),
        email.get("body"),
        _thread_context(thread, email["message_id"]),
        sender=email.get("sender"),
    )
    record_history(
        db,
        email_row.id,
        "PREPROCESS",
        "COMPLETED",
        trigger_source=trigger_source,
        summary="Preprocessed email and thread context",
        started_at=pre_start,
    )

    ai_start = datetime.now(timezone.utc)
    try:
        raw = predict_with_routing(state, QUESTIONS)
        p = normalize(raw)
        policy = apply_policy(p)
        pred = EmailPrediction(
            message_id=email["message_id"],
            model=settings.laya_model,
            category=p["category"],
            intent=p["intent"],
            priority=p["priority"],
            action=p["action"],
            confidence=p["category_confidence"],
            decision=policy["decision"],
            raw_result=raw,
        )
        db.add(pred)
        email_row.processed_at = datetime.now(timezone.utc)
        db.commit()
        ai_status = "REVIEW_REQUIRED" if policy["decision"] in {"SECURITY_REVIEW", "HUMAN_REVIEW"} else "COMPLETED"
        record_history(
            db,
            email_row.id,
            "AI_ANALYSIS",
            ai_status,
            trigger_source=trigger_source,
            model_name=settings.laya_model,
            summary=f"Category={p['category']}, Priority={p['priority']}, Decision={policy['decision']}",
            started_at=ai_start,
        )
    except Exception as exc:
        err_code, err_msg = sanitize_error(exc)
        record_history(
            db,
            email_row.id,
            "AI_ANALYSIS",
            "FAILED",
            trigger_source=trigger_source,
            model_name=settings.laya_model,
            summary="AI analysis failed",
            error_code=err_code,
            error_message=err_msg,
            started_at=ai_start,
        )
        return {"error": err_msg}

    target_category = "spam" if policy["decision"] == "SECURITY_REVIEW" else p["category"]
    apply_label_with_tracking(db, gmail, email_row, target_category, trigger_source=trigger_source)
    apply_calendar_with_tracking(db, calendar, email_row, email, pred, trigger_source=trigger_source)
    return {"prediction": p, "policy": policy}
