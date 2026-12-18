from pathlib import Path
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.db.database import get_db
from app.db.models import (
    DatasetSnapshot,
    EmailMessage,
    EmailPrediction,
    FeedbackRecord,
    FeedbackRevision,
    ModelDeployment,
    ModelEvaluation,
    ModelVersion,
    TrainingJob,
)
from app.services.dataset_service import (
    create_immutable_snapshot,
    dataset_summary,
    export_snapshot,
    list_dataset_examples,
)
from app.services.feedback_service import (
    approve_feedback,
    exclude_feedback,
    get_review_queue,
    submit_feedback,
)
from app.services.training_service import (
    approve_model_version,
    cancel_training_job,
    deploy_model_version,
    list_adapters,
    rollback_model_version,
    start_training_job,
)

router = APIRouter()


def _require_admin(x_admin_token: str = Header(default="")):
    if x_admin_token != settings.admin_token:
        raise HTTPException(status_code=401, detail="Invalid admin token")


# --- Review & Feedback ---

@router.get("/review/queue")
def review_queue(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0), db: Session = Depends(get_db)):
    items = get_review_queue(db, limit=limit, offset=offset)
    return {"items": items, "count": len(items)}


@router.get("/emails/{email_id}/review")
def get_email_review(email_id: int, db: Session = Depends(get_db)):
    em = db.query(EmailMessage).filter_by(id=email_id).first()
    if not em:
        raise HTTPException(status_code=404, detail="Email not found")
    pred = db.query(EmailPrediction).filter_by(message_id=em.gmail_message_id).order_by(EmailPrediction.id.desc()).first()
    fb = db.query(FeedbackRecord).filter_by(email_id=em.id).order_by(FeedbackRecord.id.desc()).first()
    return {
        "email_id": em.id,
        "sender": em.sender,
        "subject": em.subject,
        "received_at": em.received_at.isoformat() if em.received_at else None,
        "prediction": {
            "id": pred.id,
            "model": pred.model,
            "category": pred.category,
            "priority": pred.priority,
            "action": pred.action,
            "confidence": pred.confidence,
            "decision": pred.decision,
        } if pred else None,
        "feedback": {
            "id": fb.id,
            "source": fb.source,
            "review_status": fb.review_status,
            "corrected_json": fb.corrected_json,
            "changed_fields": fb.changed_fields_json,
            "eligible_for_training": fb.eligible_for_training,
        } if fb else None,
    }


class FeedbackSubmitRequest(BaseModel):
    target: dict
    source: str = "CORRECTED"
    review_status: str = "DRAFT"
    reason: str | None = None


@router.post("/emails/{email_id}/feedback/review")
def submit_email_feedback(
    email_id: int,
    payload: FeedbackSubmitRequest,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    em = db.query(EmailMessage).filter_by(id=email_id).first()
    if not em:
        raise HTTPException(status_code=404, detail="Email not found")
    fb = submit_feedback(
        db,
        em,
        target=payload.target,
        source=payload.source,
        review_status=payload.review_status,
        reason=payload.reason,
    )
    return {"feedback_id": fb.id, "review_status": fb.review_status, "eligible_for_training": fb.eligible_for_training}


@router.get("/feedback/{feedback_id}/history")
def feedback_history(feedback_id: int, db: Session = Depends(get_db)):
    revs = db.query(FeedbackRevision).filter_by(feedback_id=feedback_id).order_by(FeedbackRevision.revision_number.asc()).all()
    return {
        "feedback_id": feedback_id,
        "revisions": [
            {
                "revision_number": r.revision_number,
                "previous_json": r.previous_json,
                "new_json": r.new_json,
                "change_reason": r.change_reason,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in revs
        ],
    }


@router.post("/feedback/{feedback_id}/approve")
def approve_feedback_endpoint(feedback_id: int, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _require_admin(x_admin_token)
    fb = db.query(FeedbackRecord).filter_by(id=feedback_id).first()
    if not fb:
        raise HTTPException(status_code=404, detail="Feedback not found")
    fb = approve_feedback(db, fb)
    return {"feedback_id": fb.id, "review_status": fb.review_status, "eligible_for_training": fb.eligible_for_training}


class ExcludeRequest(BaseModel):
    reason: str


@router.post("/feedback/{feedback_id}/exclude")
def exclude_feedback_endpoint(
    feedback_id: int,
    payload: ExcludeRequest,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    fb = db.query(FeedbackRecord).filter_by(id=feedback_id).first()
    if not fb:
        raise HTTPException(status_code=404, detail="Feedback not found")
    fb = exclude_feedback(db, fb, payload.reason)
    return {"feedback_id": fb.id, "review_status": fb.review_status, "eligible_for_training": fb.eligible_for_training}


# --- Dataset & Snapshots ---

@router.get("/training/datasets/summary")
def get_dataset_summary(db: Session = Depends(get_db)):
    return dataset_summary(db)


@router.get("/training/datasets/examples")
def get_dataset_examples(
    category: str | None = Query(default=None),
    review_status: str | None = Query(default=None),
    source: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    items = list_dataset_examples(db, category=category, review_status=review_status, source=source)
    return {"items": items, "count": len(items)}


class SnapshotCreateRequest(BaseModel):
    name: str
    filters: dict | None = None


@router.post("/training/datasets/snapshots")
def create_snapshot_endpoint(
    payload: SnapshotCreateRequest,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    snap = create_immutable_snapshot(db, payload.name, payload.filters)
    return {
        "id": snap.id,
        "name": snap.name,
        "content_hash": snap.content_hash,
        "manifest": snap.manifest_json,
        "status": snap.status,
    }


@router.get("/training/datasets/snapshots")
def list_snapshots_endpoint(db: Session = Depends(get_db)):
    snaps = db.query(DatasetSnapshot).order_by(DatasetSnapshot.id.desc()).all()
    return {
        "snapshots": [
            {
                "id": s.id,
                "name": s.name,
                "content_hash": s.content_hash,
                "manifest": s.manifest_json,
                "status": s.status,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in snaps
        ]
    }


@router.get("/training/datasets/snapshots/{snapshot_id}")
def get_snapshot_endpoint(snapshot_id: int, db: Session = Depends(get_db)):
    s = db.query(DatasetSnapshot).filter_by(id=snapshot_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return {"id": s.id, "name": s.name, "content_hash": s.content_hash, "manifest": s.manifest_json, "status": s.status}


@router.post("/training/datasets/snapshots/{snapshot_id}/validate")
def validate_snapshot_endpoint(snapshot_id: int, db: Session = Depends(get_db)):
    s = db.query(DatasetSnapshot).filter_by(id=snapshot_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    manifest = s.manifest_json or {}
    return {"snapshot_id": s.id, "valid": manifest.get("total_included", 0) > 0, "manifest": manifest}


@router.post("/training/datasets/snapshots/{snapshot_id}/export")
def export_snapshot_endpoint(
    snapshot_id: int,
    fmt: str = Query(default="jsonl"),
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    s = db.query(DatasetSnapshot).filter_by(id=snapshot_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return export_snapshot(s, fmt=fmt)


# --- Training & Evaluation ---

@router.get("/training/adapters")
def get_training_adapters():
    return {"adapters": list_adapters()}


class TrainingJobCreateRequest(BaseModel):
    snapshot_id: int
    strategy: str = "CLASSIFIER"
    config: dict | None = None


@router.post("/training/jobs")
def create_training_job_endpoint(
    payload: TrainingJobCreateRequest,
    x_admin_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    _require_admin(x_admin_token)
    try:
        job = start_training_job(db, payload.snapshot_id, payload.strategy, payload.config, run_async=True)
        return {"job_id": job.id, "status": job.status, "strategy": job.strategy}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/training/jobs")
def list_training_jobs_endpoint(db: Session = Depends(get_db)):
    jobs = db.query(TrainingJob).order_by(TrainingJob.id.desc()).all()
    return {
        "jobs": [
            {
                "id": j.id,
                "snapshot_id": j.snapshot_id,
                "strategy": j.strategy,
                "base_model": j.base_model,
                "status": j.status,
                "progress": j.progress,
                "candidate_model_version_id": j.candidate_model_version_id,
                "error_summary": j.error_summary,
                "started_at": j.started_at.isoformat() if j.started_at else None,
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in jobs
        ]
    }


@router.get("/training/jobs/{job_id}")
def get_training_job_endpoint(job_id: int, db: Session = Depends(get_db)):
    j = db.query(TrainingJob).filter_by(id=job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail="Training job not found")
    return {
        "id": j.id,
        "snapshot_id": j.snapshot_id,
        "strategy": j.strategy,
        "status": j.status,
        "progress": j.progress,
        "candidate_model_version_id": j.candidate_model_version_id,
        "error_summary": j.error_summary,
    }


@router.post("/training/jobs/{job_id}/cancel")
def cancel_training_job_endpoint(job_id: int, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _require_admin(x_admin_token)
    j = db.query(TrainingJob).filter_by(id=job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail="Training job not found")
    j = cancel_training_job(db, j)
    return {"job_id": j.id, "status": j.status}


@router.get("/training/jobs/{job_id}/logs")
def get_training_job_logs(job_id: int, db: Session = Depends(get_db)):
    j = db.query(TrainingJob).filter_by(id=job_id).first()
    if not j:
        raise HTTPException(status_code=404, detail="Training job not found")
    if not j.log_path or not Path(j.log_path).exists():
        return {"job_id": j.id, "logs": ""}
    return {"job_id": j.id, "logs": Path(j.log_path).read_text(encoding="utf-8")[-8000:]}


@router.post("/models/{model_version_id}/evaluate")
def evaluate_model_endpoint(model_version_id: int, db: Session = Depends(get_db)):
    mv = db.query(ModelVersion).filter_by(id=model_version_id).first()
    if not mv:
        raise HTTPException(status_code=404, detail="Model version not found")
    ev = db.query(ModelEvaluation).filter_by(model_version_id=mv.id).order_by(ModelEvaluation.id.desc()).first()
    return {"model_version_id": mv.id, "metrics": mv.evaluation_json, "evaluation_id": ev.id if ev else None}


# --- Registry & Deployment ---

@router.get("/models")
def list_models_endpoint(db: Session = Depends(get_db)):
    models = db.query(ModelVersion).order_by(ModelVersion.id.desc()).all()
    return {
        "models": [
            {
                "id": m.id,
                "name": m.name,
                "strategy": m.strategy,
                "base_model": m.base_model,
                "status": m.status,
                "artifact_hash": m.artifact_hash,
                "evaluation": m.evaluation_json,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "deployed_at": m.deployed_at.isoformat() if m.deployed_at else None,
            }
            for m in models
        ]
    }


@router.get("/models/deployments")
def list_deployments_endpoint(db: Session = Depends(get_db)):
    deps = db.query(ModelDeployment).order_by(ModelDeployment.id.desc()).all()
    return {
        "deployments": [
            {
                "id": d.id,
                "model_version_id": d.model_version_id,
                "previous_model_version_id": d.previous_model_version_id,
                "action": d.action,
                "status": d.status,
                "result_summary": d.result_summary,
                "initiated_at": d.initiated_at.isoformat() if d.initiated_at else None,
            }
            for d in deps
        ]
    }


@router.get("/models/active")
def get_active_model_endpoint(db: Session = Depends(get_db)):
    mv = db.query(ModelVersion).filter_by(status="DEPLOYED").first()
    return {
        "active_model": mv.name if mv else settings.laya_model,
        "strategy": mv.strategy if mv else "OLLAMA_BASELINE",
        "model_version_id": mv.id if mv else None,
        "shadow_mode": settings.model_shadow_mode,
    }


@router.get("/models/{model_version_id}")
def get_model_endpoint(model_version_id: int, db: Session = Depends(get_db)):
    m = db.query(ModelVersion).filter_by(id=model_version_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Model version not found")
    return {
        "id": m.id,
        "name": m.name,
        "strategy": m.strategy,
        "base_model": m.base_model,
        "status": m.status,
        "artifact_hash": m.artifact_hash,
        "evaluation": m.evaluation_json,
    }


@router.post("/models/{model_version_id}/approve")
def approve_model_endpoint(model_version_id: int, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _require_admin(x_admin_token)
    m = db.query(ModelVersion).filter_by(id=model_version_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Model version not found")
    try:
        m = approve_model_version(db, m)
        return {"id": m.id, "status": m.status}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/models/{model_version_id}/deploy")
def deploy_model_endpoint(model_version_id: int, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _require_admin(x_admin_token)
    m = db.query(ModelVersion).filter_by(id=model_version_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Model version not found")
    try:
        dep = deploy_model_version(db, m)
        return {"deployment_id": dep.id, "status": dep.status, "result_summary": dep.result_summary}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/models/{model_version_id}/rollback")
def rollback_model_endpoint(model_version_id: int, x_admin_token: str = Header(default=""), db: Session = Depends(get_db)):
    _require_admin(x_admin_token)
    m = db.query(ModelVersion).filter_by(id=model_version_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Model version not found")
    dep = rollback_model_version(db, m)
    return {"deployment_id": dep.id, "status": dep.status, "result_summary": dep.result_summary}
