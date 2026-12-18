import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session

from app.ai.training.adapters.classifier import ClassifierTrainingAdapter
from app.ai.training.adapters.laya_finetune import LayaFinetuneAdapter
from app.config import settings
from app.db.database import SessionLocal
from app.db.models import (
    DatasetSnapshot,
    ModelDeployment,
    ModelEvaluation,
    ModelVersion,
    TrainingJob,
)

ADAPTERS = {
    "CLASSIFIER": ClassifierTrainingAdapter(),
    "LAYA_FINETUNE": LayaFinetuneAdapter(),
}


def get_adapter(strategy: str):
    key = strategy.upper()
    if key not in ADAPTERS:
        raise ValueError(f"Unsupported training strategy: {strategy}")
    return ADAPTERS[key]


def list_adapters() -> list[dict]:
    out = []
    for name, adapter in ADAPTERS.items():
        env = adapter.validate_environment({})
        out.append({"strategy": name, **env})
    return out


def _write_log(log_path: Path, message: str):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {message}\n")


def _run_training_worker(job_id: int):
    db = SessionLocal()
    try:
        job = db.query(TrainingJob).filter_by(id=job_id).first()
        if not job or job.status == "CANCELLED":
            return
        snap = db.query(DatasetSnapshot).filter_by(id=job.snapshot_id).first()
        adapter = get_adapter(job.strategy)
        log_path = Path(job.log_path)

        job.status = "VALIDATING"
        job.started_at = datetime.now(timezone.utc)
        job.progress = 0.05
        db.commit()
        _write_log(log_path, f"Validating environment and snapshot {snap.id}")

        env = adapter.validate_environment(job.config_json or {})
        if not env.get("available"):
            raise RuntimeError(env.get("reason", "Adapter unavailable"))
        adapter.validate_dataset(snap.artifact_directory, job.config_json or {})

        if job.status == "CANCELLED":
            return

        job.status = "RUNNING"
        job.progress = 0.2
        db.commit()

        out_dir = Path(settings.training_artifact_dir) / f"job_{job.id}"

        def on_progress(pct: float, msg: str):
            job.progress = pct
            db.commit()
            _write_log(log_path, msg)

        adapter.train(snap.artifact_directory, str(out_dir), job.config_json or {}, progress_callback=on_progress)
        pkg = adapter.package_artifact(str(out_dir), job.config_json or {})

        job.status = "EVALUATING"
        job.progress = 0.9
        db.commit()

        test_file = Path(snap.artifact_directory) / "test.jsonl"
        eval_target = test_file if test_file.exists() and test_file.stat().st_size > 0 else (Path(snap.artifact_directory) / "train.jsonl")
        metrics = adapter.evaluate(pkg["artifact_path"], str(eval_target), job.config_json or {})

        mv = ModelVersion(
            name=f"{job.strategy.lower()}-snap{snap.id}-job{job.id}",
            strategy=job.strategy,
            base_model=job.base_model,
            artifact_path=pkg["artifact_path"],
            artifact_hash=pkg["artifact_hash"],
            training_job_id=job.id,
            snapshot_id=snap.id,
            evaluation_json=metrics,
            status="CANDIDATE",
        )
        db.add(mv)
        db.commit()

        ev = ModelEvaluation(
            model_version_id=mv.id,
            snapshot_id=snap.id,
            metrics_json=metrics,
            comparison_json={"baseline": settings.laya_model},
            passed=True,
        )
        db.add(ev)

        job.candidate_model_version_id = mv.id
        job.status = "COMPLETED"
        job.progress = 1.0
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        _write_log(log_path, f"Completed. Candidate ModelVersion id={mv.id}, macro_f1={metrics.get('macro_f1')}")
    except Exception as exc:
        db.rollback()
        job = db.query(TrainingJob).filter_by(id=job_id).first()
        if job:
            job.status = "FAILED"
            job.error_summary = str(exc)[:450]
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            if job.log_path:
                _write_log(Path(job.log_path), f"FAILED: {str(exc)[:450]}")
    finally:
        db.close()


def start_training_job(db: Session, snapshot_id: int, strategy: str = "CLASSIFIER", config: dict | None = None, run_async: bool = True) -> TrainingJob:
    if not settings.training_enabled:
        raise ValueError("Training is disabled by configuration")
    active = db.query(TrainingJob).filter(TrainingJob.status.in_(["QUEUED", "VALIDATING", "PREPARING", "RUNNING", "EVALUATING"])).count()
    if active >= settings.training_max_concurrent_jobs:
        raise ValueError("Another training job is already running")

    snap = db.query(DatasetSnapshot).filter_by(id=snapshot_id).first()
    if not snap:
        raise ValueError("Dataset snapshot not found")

    adapter = get_adapter(strategy)
    env = adapter.validate_environment(config or {})
    if not env.get("available"):
        raise ValueError(env.get("reason", "Adapter unavailable"))

    log_dir = Path(settings.training_data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    job = TrainingJob(
        snapshot_id=snap.id,
        strategy=strategy.upper(),
        base_model=settings.laya_model if strategy.upper() == "LAYA_FINETUNE" else "tfidf-nb-cpu",
        config_json=config or {},
        status="QUEUED",
        progress=0.0,
    )
    db.add(job)
    db.commit()

    job.log_path = str(log_dir / f"job_{job.id}.log")
    db.commit()

    if run_async:
        t = threading.Thread(target=_run_training_worker, args=(job.id,), daemon=True)
        t.start()
    else:
        _run_training_worker(job.id)
        db.refresh(job)
    return job


def cancel_training_job(db: Session, job: TrainingJob) -> TrainingJob:
    if job.status in {"COMPLETED", "FAILED", "CANCELLED"}:
        return job
    job.status = "CANCELLED"
    job.completed_at = datetime.now(timezone.utc)
    db.commit()
    return job


def approve_model_version(db: Session, mv: ModelVersion) -> ModelVersion:
    if mv.status not in {"CANDIDATE", "RETIRED"}:
        raise ValueError(f"Cannot approve model in status {mv.status}")
    mv.status = "APPROVED"
    mv.approved_at = datetime.now(timezone.utc)
    db.commit()
    return mv


def deploy_model_version(db: Session, mv: ModelVersion) -> ModelDeployment:
    if settings.model_deployment_require_approval and mv.status != "APPROVED":
        raise ValueError("Model must be APPROVED before deployment")

    artifact = Path(mv.artifact_path)
    if not artifact.exists():
        raise ValueError("Model artifact file missing")
    actual_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if actual_hash != mv.artifact_hash:
        raise ValueError("Artifact checksum verification failed")

    # Isolated health check: verify JSON loads cleanly
    json.loads(artifact.read_text(encoding="utf-8"))

    prev = db.query(ModelVersion).filter_by(status="DEPLOYED").first()
    prev_id = prev.id if prev else None
    if prev and prev.id != mv.id:
        prev.status = "RETIRED"

    mv.status = "DEPLOYED"
    mv.deployed_at = datetime.now(timezone.utc)
    dep = ModelDeployment(
        model_version_id=mv.id,
        previous_model_version_id=prev_id,
        action="DEPLOY",
        status="COMPLETED",
        completed_at=datetime.now(timezone.utc),
        result_summary=f"Deployed {mv.name} (checksum verified)",
    )
    db.add(dep)
    db.commit()
    return dep


def rollback_model_version(db: Session, target_mv: ModelVersion) -> ModelDeployment:
    current = db.query(ModelVersion).filter_by(status="DEPLOYED").first()
    if current and current.id != target_mv.id:
        current.status = "RETIRED"
    target_mv.status = "DEPLOYED"
    target_mv.deployed_at = datetime.now(timezone.utc)
    dep = ModelDeployment(
        model_version_id=target_mv.id,
        previous_model_version_id=current.id if current else None,
        action="ROLLBACK",
        status="COMPLETED",
        completed_at=datetime.now(timezone.utc),
        result_summary=f"Rolled back to {target_mv.name}",
    )
    db.add(dep)
    db.commit()
    return dep
