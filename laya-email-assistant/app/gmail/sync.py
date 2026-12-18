from datetime import datetime, timedelta, timezone
from googleapiclient.errors import HttpError
from app.config import settings
from app.gmail.parser import parse_message
from app.db.models import EmailMessage, SyncState
from app.services.operations import record_history
from app.services.pipeline import process_email

def _get_history(db):
    row = db.query(SyncState).order_by(SyncState.id.desc()).first()
    return row.history_id if row else None
def _save_history(db, history_id):
    row = db.query(SyncState).order_by(SyncState.id.desc()).first()
    if row: row.history_id = str(history_id)
    else: db.add(SyncState(history_id=str(history_id)))
    db.commit()
def sync_mailbox(db, gmail, calendar, initial=False, trigger_source="AUTOMATIC"):
    profile = gmail.users().getProfile(userId="me").execute()
    current_history = str(profile["historyId"])
    start = _get_history(db)
    start = None
    ids=[]
    if start and not initial:
        try:
            page = gmail.users().history().list(userId="me", startHistoryId=start, historyTypes=["messageAdded"]).execute()
            while True:
                for h in page.get("history", []):
                    for added in h.get("messagesAdded", []): ids.append(added["message"]["id"])
                token=page.get("nextPageToken")
                if not token: break
                page=gmail.users().history().list(userId="me", startHistoryId=start, historyTypes=["messageAdded"], pageToken=token).execute()
        except HttpError as e:
            if e.resp.status != 404: raise
            start=None
    if not start or initial:
        after=int((datetime.now(timezone.utc)-timedelta(days=settings.initial_sync_days)).timestamp())
        page=gmail.users().messages().list(userId="me", q=f"in:inbox after:{after}", maxResults=min(settings.max_emails_per_sync,500)).execute()
        ids.extend(m["id"] for m in page.get("messages", []))
    unique=list(dict.fromkeys(ids))[:settings.max_emails_per_sync]
    processed=0
    for mid in unique:
        if db.query(EmailMessage).filter_by(gmail_message_id=mid).first(): continue
        raw=gmail.users().messages().get(userId="me", id=mid, format="full").execute()
        email=parse_message(raw)
        row=EmailMessage(gmail_message_id=mid, gmail_thread_id=email["thread_id"], sender=email["sender"], subject=email["subject"], body=email["body"], received_at=email["received_at"], history_id=current_history)
        db.add(row); db.commit()
        record_history(db, row.id, "GMAIL_FETCH", "COMPLETED", trigger_source=trigger_source, summary="Fetched email from Gmail")
        thread=gmail.users().threads().get(userId="me", id=email["thread_id"], format="full").execute()
        # Current email is the item being classified; thread context is bounded and sanitized.
        process_email(db, gmail, calendar, email, thread, trigger_source=trigger_source)
        processed+=1
    _save_history(db,current_history)
    return {"processed":processed,"history_id":current_history}
