from datetime import datetime
from zoneinfo import ZoneInfo
from app.services.deadlines import inferred_deadline

def test_inferred_next_business_day():
    dt=datetime(2026,12,4,16,0,tzinfo=ZoneInfo("Asia/Kolkata")) # Friday
    result=inferred_deadline(dt)
    due=datetime.fromisoformat(result["due_at"])
    assert due.weekday()==0
    assert due.hour==10
    assert result["kind"]=="INFERRED"
