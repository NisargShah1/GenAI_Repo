from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from hashlib import sha256
from googleapiclient.errors import HttpError
from app.config import settings

def make_event(email, action, due_at, deadline_kind, priority):
    tz=ZoneInfo(settings.google_timezone)
    start=datetime.fromisoformat(due_at)
    if start.tzinfo is None: start=start.replace(tzinfo=tz)
    end=start+timedelta(minutes=settings.reminder_duration_minutes)
    raw=f"{email['message_id']}:{action}"
    event_id=sha256(raw.encode()).hexdigest()[:40]
    return {"id":event_id,"summary":f"[{['Low','Medium','High','Critical'][priority]}] {action.replace('_',' ').title()}: {email['subject'][:100]}",
      "description":f"Created by Laya Gmail Assistant.\nDeadline type: {deadline_kind}\nSource: Gmail message {email['message_id']} (thread {email['thread_id']})\nFrom: {email['sender']}\nSubject: {email['subject']}\nAction: {action}\n\nThis reminder is an assistant suggestion; verify the source email.",
      "start":{"dateTime":start.isoformat(),"timeZone":settings.google_timezone},
      "end":{"dateTime":end.isoformat(),"timeZone":settings.google_timezone},
      "reminders":{"useDefault":False,"overrides":[{"method":"popup","minutes":settings.reminder_popup_minutes}]},
      "extendedProperties":{"private":{"source":"laya-email-assistant","gmail_message_id":email['message_id'],"action":action,"deadline_kind":deadline_kind}}}

def create_or_get(service,event):
    try: return service.events().insert(calendarId=settings.google_calendar_id,body=event).execute()
    except HttpError as exc:
        if exc.resp.status == 409:
            return service.events().get(calendarId=settings.google_calendar_id,eventId=event["id"]).execute()
        raise
