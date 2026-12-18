from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from app.config import settings
SCOPES = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.compose", "https://www.googleapis.com/auth/calendar.events"]
def credentials():
    path = Path(settings.google_token_file)
    if not path.exists(): raise RuntimeError("OAuth token missing. Run: python -m scripts.authorize")
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request()); path.write_text(creds.to_json())
    if not creds.valid: raise RuntimeError("Google credentials invalid; re-authorize")
    return creds
def gmail_service(): return build("gmail", "v1", credentials=credentials(), cache_discovery=False)
def calendar_service(): return build("calendar", "v3", credentials=credentials(), cache_discovery=False)
