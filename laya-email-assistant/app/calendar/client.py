from app.gmail.auth import calendar_service

def insert_event(event):
    service=calendar_service()
    return service.events().insert(calendarId="primary", body=event).execute()
