from app.calendar.reminders import make_event
from datetime import datetime,timezone

def test_calendar_event_idempotent_and_metadata():
    email={"message_id":"abc123","thread_id":"thread1","sender":"a@example.com","subject":"Review"}
    a=make_event(email,"investigate","2026-12-08T10:00:00+05:30","INFERRED",2)
    b=make_event(email,"investigate","2026-12-08T10:00:00+05:30","INFERRED",2)
    assert a["id"]==b["id"]
    assert a["extendedProperties"]["private"]["deadline_kind"]=="INFERRED"
    assert a["reminders"]["overrides"][0]["method"]=="popup"
