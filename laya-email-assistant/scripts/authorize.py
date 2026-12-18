from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow
from app.gmail.auth import SCOPES
from app.config import settings
Path("secrets").mkdir(exist_ok=True)
flow=InstalledAppFlow.from_client_secrets_file(settings.google_client_secret,SCOPES)
creds=flow.run_local_server(port=0,access_type="offline",prompt="consent")
Path(settings.google_token_file).write_text(creds.to_json())
print("OAuth token saved to",settings.google_token_file)
