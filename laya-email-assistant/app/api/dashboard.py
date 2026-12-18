from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import uuid
import requests
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.db.database import get_db
from app.db.models import (
    CalendarEvent,
    EmailLabel,
    EmailMessage,
    EmailPrediction,
    ProcessingHistory,
    SyncState,
)
from app.gmail.auth import calendar_service, gmail_service
from app.gmail.sync import sync_mailbox
from app.services.operations import reassess_email, retry_email_operations, sanitize_error

router = APIRouter()

PRIORITY_LABELS = {0: "LOW", 1: "MEDIUM", 2: "HIGH", 3: "CRITICAL"}
PRIORITY_VALUES = {v: k for k, v in PRIORITY_LABELS.items()}


def _require_admin(x_admin_token: str = Header(default="")):
    if x_admin_token != settings.admin_token:
        raise HTTPException(status_code=401, detail="Invalid admin token")


def _parse_date(val: str | None, end_of_day: bool = False) -> datetime | None:
    if not val:
        return None
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        tz = ZoneInfo(settings.google_timezone)
        if end_of_day and len(val) <= 10:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def _format_ts(dt: datetime | None) -> str | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _resolve_email(db: Session, email_id: str) -> EmailMessage:
    row = None
    if email_id.isdigit():
        row = db.query(EmailMessage).filter_by(id=int(email_id)).first()
    if not row:
        row = db.query(EmailMessage).filter_by(gmail_message_id=email_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Email not found")
    return row


def _compute_statuses(db: Session, email_row: EmailMessage, pred: EmailPrediction | None, labels: list[EmailLabel], events: list[CalendarEvent], history: list[ProcessingHistory]) -> tuple[str, str, str]:
    # Analysis status
    if pred:
        if pred.decision in {"SECURITY_REVIEW", "HUMAN_REVIEW"}:
            analysis_status = "REVIEW_REQUIRED"
        else:
            analysis_status = "COMPLETED"
    else:
        ai_failed = any(h.operation_type == "AI_ANALYSIS" and h.status == "FAILED" for h in history)
        analysis_status = "FAILED" if ai_failed else "PENDING"

    # Gmail label status
    if not labels:
        label_status = "NOT_REQUIRED" if pred else "PENDING"
    else:
        statuses = {lbl.status for lbl in labels}
        if statuses == {"APPLIED"}:
            label_status = "APPLIED"
        elif "APPLIED" in statuses and ("FAILED" in statuses or "PENDING" in statuses):
            label_status = "PARTIAL"
        elif "FAILED" in statuses:
            label_status = "FAILED"
        else:
            label_status = "PENDING"

    # Calendar status
    if events:
        ev_statuses = {ev.event_status for ev in events}
        if "CREATED" in ev_statuses:
            calendar_status = "CREATED"
        elif "UPDATED" in ev_statuses:
            calendar_status = "UPDATED"
        elif "FAILED" in ev_statuses:
            calendar_status = "FAILED"
        elif "SKIPPED" in ev_statuses:
            calendar_status = "SKIPPED"
        else:
            calendar_status = "PENDING"
    else:
        skipped = any(h.operation_type == "CALENDAR_SKIP" for h in history)
        if skipped:
            calendar_status = "SKIPPED"
        elif pred:
            calendar_status = "NOT_REQUIRED"
        else:
            calendar_status = "PENDING"

    return analysis_status, label_status, calendar_status


def _gmail_url(gmail_message_id: str | None) -> str | None:
    if not gmail_message_id:
        return None
    return f"https://mail.google.com/mail/u/0/#inbox/{gmail_message_id}"


def _build_email_summary(db: Session, email_row: EmailMessage) -> dict:
    pred = (
        db.query(EmailPrediction)
        .filter_by(message_id=email_row.gmail_message_id)
        .order_by(EmailPrediction.id.desc())
        .first()
    )
    labels = db.query(EmailLabel).filter_by(email_id=email_row.id).all()
    events = db.query(CalendarEvent).filter_by(email_id=email_row.id).all()
    history = db.query(ProcessingHistory).filter_by(email_id=email_row.id).all()

    analysis_status, label_status, calendar_status = _compute_statuses(db, email_row, pred, labels, events, history)

    priority_int = pred.priority if pred and pred.priority is not None else None
    priority_label = PRIORITY_LABELS.get(priority_int, "MEDIUM") if priority_int is not None else None
    action_required = bool(pred and pred.action and pred.action.lower() != "none")
    deadline = _format_ts(events[0].event_start) if events and events[0].event_start else None

    return {
        "id": email_row.id,
        "gmail_message_id": email_row.gmail_message_id,
        "gmail_thread_id": email_row.gmail_thread_id,
        "gmail_url": _gmail_url(email_row.gmail_message_id),
        "received_at": _format_ts(email_row.received_at),
        "sender": email_row.sender,
        "subject": email_row.subject,
        "category": pred.category if pred else None,
        "priority": priority_label,
        "priority_level": priority_int,
        "action_required": action_required,
        "action": pred.action if pred else None,
        "deadline": deadline,
        "analysis_status": analysis_status,
        "label_status": label_status,
        "calendar_status": calendar_status,
    }


@router.get("/dashboard/summary")
def dashboard_summary(
    from_date: str | None = Query(default=None),
    to_date: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    q = db.query(EmailMessage)
    dt_from = _parse_date(from_date)
    dt_to = _parse_date(to_date, end_of_day=True)
    if dt_from:
        q = q.filter(EmailMessage.received_at >= dt_from)
    if dt_to:
        q = q.filter(EmailMessage.received_at <= dt_to)
    emails = q.all()

    total_fetched = len(emails)
    analysis_completed = 0
    labels_applied = 0
    calendar_created = 0
    review_required = 0
    failed_operations = 0

    for em in emails:
        item = _build_email_summary(db, em)
        if item["analysis_status"] == "COMPLETED":
            analysis_completed += 1
        if item["analysis_status"] == "REVIEW_REQUIRED":
            review_required += 1
        if item["label_status"] == "APPLIED":
            labels_applied += 1
        if item["calendar_status"] in {"CREATED", "UPDATED"}:
            calendar_created += 1
        if (
            item["analysis_status"] == "FAILED"
            or item["label_status"] in {"FAILED", "PARTIAL"}
            or item["calendar_status"] == "FAILED"
        ):
            failed_operations += 1

    return {
        "total_fetched": total_fetched,
        "analysis_completed": analysis_completed,
        "labels_applied": labels_applied,
        "calendar_created": calendar_created,
        "review_required": review_required,
        "failed_operations": failed_operations,
    }


@router.get("/emails")
def list_emails(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    sender: str | None = Query(default=None),
    category: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    analysis_status: str | None = Query(default=None),
    label_status: str | None = Query(default=None),
    calendar_status: str | None = Query(default=None),
    action_required: bool | None = Query(default=None),
    calendar_created: bool | None = Query(default=None),
    review_required: bool | None = Query(default=None),
    from_date: str | None = Query(default=None),
    to_date: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    q = db.query(EmailMessage)
    dt_from = _parse_date(from_date)
    dt_to = _parse_date(to_date, end_of_day=True)
    if dt_from:
        q = q.filter(EmailMessage.received_at >= dt_from)
    if dt_to:
        q = q.filter(EmailMessage.received_at <= dt_to)
    if sender:
        q = q.filter(EmailMessage.sender.ilike(f"%{sender}%"))
    if search:
        like = f"%{search}%"
        q = q.filter((EmailMessage.sender.ilike(like)) | (EmailMessage.subject.ilike(like)))

    rows = q.order_by(EmailMessage.received_at.desc(), EmailMessage.id.desc()).all()

    items = []
    for em in rows:
        item = _build_email_summary(db, em)
        if category and (item["category"] or "").lower() != category.lower():
            continue
        if priority and (item["priority"] or "").upper() != priority.upper():
            continue
        if analysis_status and item["analysis_status"] != analysis_status.upper():
            continue
        if label_status and item["label_status"] != label_status.upper():
            continue
        if calendar_status and item["calendar_status"] != calendar_status.upper():
            continue
        if action_required is not None and item["action_required"] != action_required:
            continue
        if calendar_created is not None:
            is_created = item["calendar_status"] in {"CREATED", "UPDATED"}
            if is_created != calendar_created:
                continue
        if review_required is not None:
            is_rev = item["analysis_status"] == "REVIEW_REQUIRED"
            if is_rev != review_required:
                continue
        items.append(item)

    total = len(items)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "items": items[start:end],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/emails/{email_id}")
def get_email_detail(email_id: str, db: Session = Depends(get_db)):
    em = _resolve_email(db, email_id)
    summary = _build_email_summary(db, em)
    pred = (
        db.query(EmailPrediction)
        .filter_by(message_id=em.gmail_message_id)
        .order_by(EmailPrediction.id.desc())
        .first()
    )
    raw = pred.raw_result or {} if pred else {}
    analysis = None
    if pred:
        analysis = {
            "category": pred.category,
            "secondary_categories": raw.get("secondary_categories", []),
            "priority": PRIORITY_LABELS.get(pred.priority, "MEDIUM") if pred.priority is not None else None,
            "action_required": bool(pred.action and pred.action.lower() != "none"),
            "action_description": pred.action,
            "owner": raw.get("owner"),
            "deadline": summary["deadline"],
            "deadline_source": raw.get("deadline_source", "UNKNOWN"),
            "model_name": pred.model,
            "confidence": pred.confidence,
            "confidence_note": "Model confidence is a heuristic score, not a calibrated probability.",
            "decision": pred.decision,
            "review_reason": pred.decision if pred.decision in {"SECURITY_REVIEW", "HUMAN_REVIEW"} else None,
        }
    return {
        **summary,
        "processed_at": _format_ts(em.processed_at),
        "analysis": analysis,
    }


@router.get("/emails/{email_id}/labels")
def get_email_labels(email_id: str, db: Session = Depends(get_db)):
    em = _resolve_email(db, email_id)
    rows = db.query(EmailLabel).filter_by(email_id=em.id).order_by(EmailLabel.id.asc()).all()
    return {
        "email_id": em.id,
        "labels": [
            {
                "id": r.id,
                "label_name": r.label_name,
                "gmail_label_id": r.gmail_label_id,
                "status": r.status,
                "applied_at": _format_ts(r.applied_at),
                "last_attempt_at": _format_ts(r.last_attempt_at),
                "error_code": r.error_code,
                "error_message": r.error_message,
            }
            for r in rows
        ],
    }


@router.get("/emails/{email_id}/events")
def get_email_events(email_id: str, db: Session = Depends(get_db)):
    em = _resolve_email(db, email_id)
    rows = db.query(CalendarEvent).filter_by(email_id=em.id).order_by(CalendarEvent.id.asc()).all()
    return {
        "email_id": em.id,
        "events": [
            {
                "id": r.id,
                "google_event_id": r.google_event_id,
                "event_title": r.event_title,
                "event_start": _format_ts(r.event_start),
                "event_end": _format_ts(r.event_end),
                "event_status": r.event_status,
                "event_url": r.event_url,
                "deadline_source": r.deadline_source,
                "reminder_minutes": settings.reminder_popup_minutes,
                "last_attempt_at": _format_ts(r.last_attempt_at),
                "error_code": r.error_code,
                "error_message": r.error_message,
            }
            for r in rows
        ],
    }


@router.get("/emails/{email_id}/history")
def get_email_history(email_id: str, db: Session = Depends(get_db)):
    em = _resolve_email(db, email_id)
    rows = (
        db.query(ProcessingHistory)
        .filter_by(email_id=em.id)
        .order_by(ProcessingHistory.started_at.asc(), ProcessingHistory.id.asc())
        .all()
    )
    return {
        "email_id": em.id,
        "history": [
            {
                "id": r.id,
                "operation_type": r.operation_type,
                "status": r.status,
                "attempt_number": r.attempt_number,
                "started_at": _format_ts(r.started_at),
                "completed_at": _format_ts(r.completed_at),
                "trigger_source": r.trigger_source,
                "model_name": r.model_name,
                "summary": r.summary,
                "error_code": r.error_code,
                "error_message": r.error_message,
            }
            for r in rows
        ],
    }


class RetryRequest(BaseModel):
    operations: list[str]


@router.post("/emails/{email_id}/retry")
def retry_operations(
    email_id: str,
    payload: RetryRequest,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    em = _resolve_email(db, email_id)
    try:
        results = retry_email_operations(db, gmail_service(), calendar_service(), em, payload.operations)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        _, msg = sanitize_error(exc)
        raise HTTPException(status_code=502, detail=msg)
    return {"email_id": em.id, "operations": results}


@router.post("/emails/{email_id}/reassess")
def reassess_email_endpoint(
    email_id: str,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    em = _resolve_email(db, email_id)
    try:
        result = reassess_email(db, gmail_service(), calendar_service(), em)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        _, msg = sanitize_error(exc)
        raise HTTPException(status_code=502, detail=msg)
    return {"email_id": em.id, **result}


@router.get("/dashboard/status")
def dashboard_status(db: Session = Depends(get_db)):
    sync_row = db.query(SyncState).order_by(SyncState.id.desc()).first()
    ollama_available = False
    try:
        resp = requests.get(f"{settings.ollama_url}/api/tags", timeout=1.5)
        ollama_available = resp.status_code == 200
    except Exception:
        ollama_available = False

    return {
        "last_sync_at": _format_ts(sync_row.updated_at) if sync_row else None,
        "history_id": sync_row.history_id if sync_row else None,
        "ollama_available": ollama_available,
        "model_name": settings.laya_model,
        "timezone": settings.google_timezone,
        "calendar_policy": settings.calendar_policy,
        "sync_interval_seconds": settings.sync_interval_seconds,
    }


@router.post("/admin/sync")
def manual_sync(
    clear_history: bool = Query(default=False),
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    job_id = str(uuid.uuid4())[:8]
    started_at = datetime.now(timezone.utc)
    try:
        if clear_history:
            db.query(SyncState).delete()
            db.commit()
        res = sync_mailbox(
            db,
            gmail_service(),
            calendar_service(),
            initial=clear_history,
            trigger_source="MANUAL",
        )
        return {
            "job_id": job_id,
            "status": "COMPLETED",
            "clear_history": clear_history,
            "started_at": started_at.isoformat(),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            **res,
        }
    except Exception as exc:
        _, msg = sanitize_error(exc)
        raise HTTPException(status_code=502, detail=f"Sync failed: {msg}")
