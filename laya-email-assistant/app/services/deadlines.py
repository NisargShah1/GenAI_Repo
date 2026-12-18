from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
import dateparser
from dateparser.search import search_dates
from app.config import settings

def _business_day(dt):
    while dt.weekday() >= 5: dt += timedelta(days=1)
    return dt

def extract_deadline(text, received_at):
    tz=ZoneInfo(settings.google_timezone)
    base=received_at.astimezone(tz) if received_at.tzinfo else received_at.replace(tzinfo=tz)
    matches=search_dates(text, settings={"RELATIVE_BASE":base,"TIMEZONE":settings.google_timezone,"TO_TIMEZONE":settings.google_timezone,"RETURN_AS_TIMEZONE_AWARE":True,"PREFER_DATES_FROM":"future","STRICT_PARSING":False})
    if not matches: return None
    # Choose the final date mention in the current message. Caller must pass cleaned current body only.
    phrase, parsed=matches[-1]
    if parsed.tzinfo is None: parsed=parsed.replace(tzinfo=tz)
    # Date-only / midnight parse: use configured reminder time.
    if parsed.hour == 0 and parsed.minute == 0:
        hh,mm=map(int,settings.default_reminder_time.split(":"))
        parsed=parsed.replace(hour=hh,minute=mm)
    return {"text":phrase,"due_at":parsed.isoformat(),"kind":"EXPLICIT"}

def inferred_deadline(received_at):
    tz=ZoneInfo(settings.google_timezone)
    base=received_at.astimezone(tz) if received_at.tzinfo else received_at.replace(tzinfo=tz)
    due=_business_day(base+timedelta(days=1))
    hh,mm=map(int,settings.default_reminder_time.split(":"))
    due=due.replace(hour=hh,minute=mm,second=0,microsecond=0)
    if due <= base:
        due=_business_day(base+timedelta(days=1)).replace(hour=hh,minute=mm,second=0,microsecond=0)
    return {"text":"Inferred next-business-day reminder","due_at":due.isoformat(),"kind":"INFERRED"}
