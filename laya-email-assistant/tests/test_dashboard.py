from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.db.database import get_db
from app.db.models import Base, CalendarEvent, EmailLabel, EmailMessage, EmailPrediction, ProcessingHistory, SyncState
from app.main import app
from app.services.operations import build_ai_state, retry_email_operations


def _make_test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def test_dashboard_summary_filters_detail_and_retry(monkeypatch):
    Session = _make_test_db()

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
    em1 = EmailMessage(
        gmail_message_id="msg-1",
        gmail_thread_id="thr-1",
        sender="alice@example.com",
        subject="Project Deadline Tomorrow",
        body="Please submit the report by tomorrow 10am.",
        received_at=now,
    )
    em2 = EmailMessage(
        gmail_message_id="msg-2",
        gmail_thread_id="thr-2",
        sender="bob@example.com",
        subject="Weekly Newsletter",
        body="Just an update.",
        received_at=now,
    )
    db.add_all([em1, em2])
    db.commit()

    db.add_all([
        EmailPrediction(
            message_id="msg-1",
            model="laya",
            category="action_required",
            intent="task",
            priority=2,
            action="submit_report",
            confidence=0.92,
            decision="AUTO_APPLY",
            raw_result={"category": "action_required", "priority": 2, "action": "submit_report", "requires_reminder": 0.9},
        ),
        EmailPrediction(
            message_id="msg-2",
            model="laya",
            category="information",
            intent="fyi",
            priority=0,
            action="none",
            confidence=0.88,
            decision="AUTO_APPLY",
            raw_result={"category": "information", "priority": 0, "action": "none", "requires_reminder": 0.1},
        ),
    ])
    db.add_all([
        EmailLabel(email_id=em1.id, label_name="AI_ASSISTANT/Action-Required", status="FAILED", error_code="HTTP_503", error_message="Temporary error"),
        EmailLabel(email_id=em2.id, label_name="AI_ASSISTANT/FYI", gmail_label_id="lbl-2", status="APPLIED", applied_at=now),
        CalendarEvent(email_id=em1.id, idempotency_key="idem-1", google_event_id="evt-1", event_title="Submit Report", event_status="CREATED", event_url="https://calendar.google.com/event?eid=1"),
        ProcessingHistory(email_id=em1.id, operation_type="AI_ANALYSIS", status="COMPLETED", attempt_number=1, trigger_source="AUTOMATIC", model_name="laya"),
        ProcessingHistory(email_id=em2.id, operation_type="CALENDAR_SKIP", status="SKIPPED", attempt_number=1, trigger_source="AUTOMATIC"),
    ])
    db.commit()

    # 1. Summary counts
    r = client.get("/dashboard/summary")
    assert r.status_code == 200
    s = r.json()
    assert s["total_fetched"] == 2
    assert s["analysis_completed"] == 2
    assert s["labels_applied"] == 1
    assert s["calendar_created"] == 1
    assert s["failed_operations"] == 1

    # 2. Filtered email list
    r = client.get("/emails?search=Deadline&label_status=FAILED")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 1
    assert data["items"][0]["gmail_message_id"] == "msg-1"
    assert data["items"][0]["calendar_status"] == "CREATED"

    # 3. Detail, labels, events, history
    assert client.get(f"/emails/{em1.id}").status_code == 200
    assert len(client.get(f"/emails/{em1.id}/labels").json()["labels"]) == 1
    assert len(client.get(f"/emails/{em1.id}/events").json()["events"]) == 1
    assert len(client.get(f"/emails/{em1.id}/history").json()["history"]) == 1

    # 4. Retry failed label without rerunning AI or duplicating calendar
    monkeypatch.setattr("app.services.operations.apply_category", lambda g, mid, cat: ("AI_ASSISTANT/Action-Required", "lbl-1"))
    res = retry_email_operations(db, object(), object(), em1, ["GMAIL_LABEL", "CALENDAR"])
    assert res["GMAIL_LABEL"] == "APPLIED"
    assert res["CALENDAR"] == "CREATED"

    # 5. Auth required for retry endpoint
    r_unauth = client.post(f"/emails/{em1.id}/retry", json={"operations": ["GMAIL_LABEL"]})
    assert r_unauth.status_code == 401

    # 6. Dashboard HTML served at /
    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "Laya Gmail Assistant" in r_ui.text

    db.close()
    app.dependency_overrides.clear()


def test_retry_runs_ai_analysis_when_missing(monkeypatch):
    Session = _make_test_db()
    db = Session()
    em = EmailMessage(
        gmail_message_id="msg-no-pred",
        gmail_thread_id="thr-no-pred",
        sender="noreply@example.com",
        subject="Quarterly Policy Reminder",
        body="Please review the updated policy.",
        received_at=datetime.now(timezone.utc),
    )
    db.add(em)
    db.commit()

    class FakeLayaClient:
        def decide(self, state, questions):
            return {
                "answers": {
                    "category": {"choice": "information", "confidence": 0.9},
                    "intent": {"choice": "fyi"},
                    "priority": {"score": 1},
                    "action": {"choice": "none"},
                    "requires_reminder": {"probabilities": {"noul": 0.1}},
                    "requires_reply": {"probabilities": {"noul": 0.1}},
                    "has_deadline": {"probabilities": {"noul": 0.0}},
                    "phishing": {"probabilities": {"noul": 0.0}},
                    "human_review": {"probabilities": {"noul": 0.0}},
                }
            }

    monkeypatch.setattr("app.services.operations.LayaClient", FakeLayaClient)
    monkeypatch.setattr("app.services.operations.apply_category", lambda g, mid, cat: ("LAYA/FYI", "lbl-fyi"))

    res = retry_email_operations(db, object(), object(), em, ["GMAIL_LABEL", "CALENDAR"])
    assert res["GMAIL_LABEL"] == "APPLIED"
    assert res["CALENDAR"] == "SKIPPED"
    assert db.query(EmailPrediction).filter_by(message_id="msg-no-pred").count() == 1
    assert db.query(ProcessingHistory).filter_by(email_id=em.id, operation_type="AI_ANALYSIS").count() == 1
    db.close()


def test_build_ai_state_strips_html_and_signature():
    state = build_ai_state(
        "  Quarterly   Report  ",
        "<html><body><p>Hi team,</p><p>Please review the <b>attached</b> report.</p><br>Best regards,<br>Alice</body></html>",
        sender="alice@example.com",
    )
    assert state["from"] == "alice@example.com"
    assert "to" not in state
    assert state["subject"] == "Quarterly Report"
    assert "<" not in state["body"]
    assert "Please review the" in state["body"]
    assert "Best regards" not in state["body"]


def test_reassess_email_endpoint(monkeypatch):
    Session = _make_test_db()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    db = Session()
    em = EmailMessage(
        gmail_message_id="msg-reassess",
        gmail_thread_id="thr-reassess",
        sender="nisarg@example.com",
        subject="Issue with test application",
        body="Please check the bug in test application.",
        received_at=datetime.now(timezone.utc),
    )
    db.add(em)
    db.commit()

    class FakeLayaClient:
        def decide(self, state, questions):
            return {
                "answers": {
                    "category": {"choice": "technical", "confidence": 0.95},
                    "intent": {"choice": "support"},
                    "priority": {"score": 2},
                    "action": {"choice": "investigate"},
                    "requires_reminder": {"probabilities": {"noul": 0.2}},
                    "requires_reply": {"probabilities": {"noul": 0.8}},
                    "has_deadline": {"probabilities": {"noul": 0.0}},
                    "phishing": {"probabilities": {"noul": 0.0}},
                    "human_review": {"probabilities": {"noul": 0.0}},
                }
            }

    monkeypatch.setattr("app.services.operations.LayaClient", FakeLayaClient)
    monkeypatch.setattr("app.services.operations.apply_category", lambda g, mid, cat: ("AI_ASSISTANT/Technical", "lbl-tech"))
    monkeypatch.setattr("app.api.dashboard.gmail_service", lambda: object())
    monkeypatch.setattr("app.api.dashboard.calendar_service", lambda: object())

    r = client.post(f"/emails/{em.id}/reassess", headers={"x-admin-token": settings.admin_token})
    assert r.status_code == 200
    body = r.json()
    assert body["category"] == "technical"
    assert body["label_status"] == "APPLIED"
    assert body["calendar_status"] == "SKIPPED"

    db.close()
    app.dependency_overrides.clear()


def test_manual_sync_clear_history(monkeypatch):
    Session = _make_test_db()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    db = Session()
    db.add(SyncState(history_id="old-history-999"))
    db.commit()

    called = {}

    def fake_sync(db_sess, gmail, cal, initial=False, trigger_source="AUTOMATIC"):
        called["initial"] = initial
        called["remaining_sync_state"] = db_sess.query(SyncState).count()
        return {"processed": 3, "history_id": "new-history-1000"}

    monkeypatch.setattr("app.api.dashboard.gmail_service", lambda: object())
    monkeypatch.setattr("app.api.dashboard.calendar_service", lambda: object())
    monkeypatch.setattr("app.api.dashboard.sync_mailbox", fake_sync)

    r = client.post("/admin/sync?clear_history=true", headers={"x-admin-token": settings.admin_token})
    assert r.status_code == 200
    body = r.json()
    assert body["clear_history"] is True
    assert body["processed"] == 3
    assert called["initial"] is True
    assert called["remaining_sync_state"] == 0

    db.close()
    app.dependency_overrides.clear()


def test_retry_runs_ai_analysis_when_missing(monkeypatch):
    Session = _make_test_db()
    db = Session()
    em = EmailMessage(
        gmail_message_id="msg-no-pred",
        gmail_thread_id="thr-no-pred",
        sender="noreply@example.com",
        subject="Quarterly Policy Reminder",
        body="Please review the updated policy.",
        received_at=datetime.now(timezone.utc),
    )
    db.add(em)
    db.commit()

    class FakeLayaClient:
        def decide(self, state, questions):
            return {
                "answers": {
                    "category": {"choice": "information", "confidence": 0.9},
                    "intent": {"choice": "fyi"},
                    "priority": {"score": 1},
                    "action": {"choice": "none"},
                    "requires_reminder": {"probabilities": {"noul": 0.1}},
                    "requires_reply": {"probabilities": {"noul": 0.1}},
                    "has_deadline": {"probabilities": {"noul": 0.0}},
                    "phishing": {"probabilities": {"noul": 0.0}},
                    "human_review": {"probabilities": {"noul": 0.0}},
                }
            }

    monkeypatch.setattr("app.services.operations.LayaClient", FakeLayaClient)
    monkeypatch.setattr("app.services.operations.apply_category", lambda g, mid, cat: ("LAYA/FYI", "lbl-fyi"))

    res = retry_email_operations(db, object(), object(), em, ["GMAIL_LABEL", "CALENDAR"])
    assert res["GMAIL_LABEL"] == "APPLIED"
    assert res["CALENDAR"] == "SKIPPED"
    assert db.query(EmailPrediction).filter_by(message_id="msg-no-pred").count() == 1
    assert db.query(ProcessingHistory).filter_by(email_id=em.id, operation_type="AI_ANALYSIS").count() == 1
    db.close()


def test_build_ai_state_strips_html_and_signature():
    state = build_ai_state(
        "  Quarterly   Report  ",
        "<html><body><p>Hi team,</p><p>Please review the <b>attached</b> report.</p><br>Best regards,<br>Alice</body></html>",
        sender="alice@example.com",
    )
    assert state["from"] == "alice@example.com"
    assert "to" not in state
    assert state["subject"] == "Quarterly Report"
    assert "<" not in state["body"]
    assert "Please review the" in state["body"]
    assert "Best regards" not in state["body"]


def test_reassess_email_endpoint(monkeypatch):
    Session = _make_test_db()

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    db = Session()
    em = EmailMessage(
        gmail_message_id="msg-reassess",
        gmail_thread_id="thr-reassess",
        sender="nisarg@example.com",
        subject="Issue with test application",
        body="Please check the bug in test application.",
        received_at=datetime.now(timezone.utc),
    )
    db.add(em)
    db.commit()

    class FakeLayaClient:
        def decide(self, state, questions):
            return {
                "answers": {
                    "category": {"choice": "technical", "confidence": 0.95},
                    "intent": {"choice": "support"},
                    "priority": {"score": 2},
                    "action": {"choice": "investigate"},
                    "requires_reminder": {"probabilities": {"noul": 0.2}},
                    "requires_reply": {"probabilities": {"noul": 0.8}},
                    "has_deadline": {"probabilities": {"noul": 0.0}},
                    "phishing": {"probabilities": {"noul": 0.0}},
                    "human_review": {"probabilities": {"noul": 0.0}},
                }
            }

    monkeypatch.setattr("app.services.operations.LayaClient", FakeLayaClient)
    monkeypatch.setattr("app.services.operations.apply_category", lambda g, mid, cat: ("AI_ASSISTANT/Technical", "lbl-tech"))
    monkeypatch.setattr("app.api.dashboard.gmail_service", lambda: object())
    monkeypatch.setattr("app.api.dashboard.calendar_service", lambda: object())

    r = client.post(f"/emails/{em.id}/reassess", headers={"x-admin-token": settings.admin_token})
    assert r.status_code == 200
    body = r.json()
    assert body["category"] == "technical"
    assert body["label_status"] == "APPLIED"
    assert body["calendar_status"] == "SKIPPED"

    db.close()
    app.dependency_overrides.clear()
