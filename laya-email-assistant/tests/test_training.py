from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db.database import get_db
from app.db.models import Base, EmailMessage, EmailPrediction, FeedbackRevision
from app.main import app
from app.services.training_service import start_training_job


def _make_test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_feedback_snapshot_training_deploy_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "training_data_dir", str(tmp_path / "training"))
    monkeypatch.setattr(settings, "training_export_dir", str(tmp_path / "exports"))
    monkeypatch.setattr(settings, "training_artifact_dir", str(tmp_path / "artifacts"))

    Session = _make_test_db()
    monkeypatch.setattr("app.services.training_service.SessionLocal", Session)

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    db = Session()
    now = datetime.now(timezone.utc)
    samples = [
        ("m1", "t1", "Server outage in prod", "API is returning 500 errors", "ACTION_REQUIRED"),
        ("m2", "t2", "Weekly newsletter", "Here is our weekly digest", "INFORMATIONAL"),
        ("m3", "t3", "Urgent database alert", "Disk space critical on prod DB", "ACTION_REQUIRED"),
        ("m4", "t4", "Company townhall", "Join us for the quarterly update", "INFORMATIONAL"),
        ("m5", "t5", "Action needed: approve PR", "Please review and merge PR #42", "ACTION_REQUIRED"),
    ]
    email_ids = []
    for mid, tid, subj, body, cat in samples:
        em = EmailMessage(gmail_message_id=mid, gmail_thread_id=tid, sender="user@example.com", subject=subj, body=body, received_at=now)
        db.add(em)
        db.commit()
        email_ids.append((em.id, cat))
        db.add(EmailPrediction(message_id=mid, model="laya", category=cat, priority=1, action="none", confidence=0.8, decision="AUTO_APPLY"))
        db.commit()

    # 1. Review queue & feedback submission with revision history
    assert client.get("/review/queue").json()["count"] == 5
    headers = {"x-admin-token": settings.admin_token}
    for eid, cat in email_ids:
        r = client.post(
            f"/emails/{eid}/feedback/review",
            headers=headers,
            json={"target": {"category": cat, "priority": "HIGH"}, "source": "CORRECTED", "review_status": "APPROVED"},
        )
        assert r.status_code == 200
    assert db.query(FeedbackRevision).count() == 5

    # 2. LAYA_FINETUNE is disabled by feasibility gate
    adapters = client.get("/training/adapters").json()["adapters"]
    laya_ad = next(a for a in adapters if a["strategy"] == "LAYA_FINETUNE")
    assert laya_ad["available"] is False

    # 3. Create immutable snapshot & export
    snap_res = client.post("/training/datasets/snapshots", headers=headers, json={"name": "test-snap"})
    assert snap_res.status_code == 200
    snap_id = snap_res.json()["id"]
    exp_res = client.post(f"/training/datasets/snapshots/{snap_id}/export?fmt=csv", headers=headers)
    assert exp_res.status_code == 200
    assert len(exp_res.json()["files"]) >= 1

    # 4. Run CLASSIFIER training synchronously for deterministic test
    job = start_training_job(db, snap_id, strategy="CLASSIFIER", run_async=False)
    assert job.status == "COMPLETED"
    mv_id = job.candidate_model_version_id
    assert mv_id is not None

    # 5. Approve, deploy, and rollback
    assert client.post(f"/models/{mv_id}/deploy", headers=headers).status_code == 400  # requires approval
    assert client.post(f"/models/{mv_id}/approve", headers=headers).json()["status"] == "APPROVED"
    assert client.post(f"/models/{mv_id}/deploy", headers=headers).json()["status"] == "COMPLETED"
    assert client.get("/models/active").json()["model_version_id"] == mv_id
    assert client.post(f"/models/{mv_id}/rollback", headers=headers).json()["status"] == "COMPLETED"

    db.close()
    app.dependency_overrides.clear()
