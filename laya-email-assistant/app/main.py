from pathlib import Path
from fastapi import FastAPI, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from app.db.database import get_db, engine
from app.db.models import Base, EmailMessage, EmailPrediction, EmailFeedback, EmailReminder
from app.config import settings
from app.gmail.auth import calendar_service
from app.api.dashboard import router as dashboard_router
from app.api.training import router as training_router

app = FastAPI(title="Local Gmail Decision Assistant", version="1.2.0")
app.include_router(dashboard_router)
app.include_router(training_router)

STATIC_DIR = Path(__file__).resolve().parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.on_event("startup")
def initialize_local_database():
    Base.metadata.create_all(bind=engine)

@app.get("/", include_in_schema=False)
def serve_dashboard():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(404, "Dashboard UI not found")
    return FileResponse(str(index_file))

def admin(x_admin_token):
    if x_admin_token != settings.admin_token: raise HTTPException(401,"Invalid admin token")

@app.get("/health")
def health(): return {"status":"ok","model":settings.laya_model,"calendar_policy":settings.calendar_policy}
@app.get("/emails/{message_id}/decision")
def get_decision(message_id:str,db:Session=Depends(get_db)):
    row=db.query(EmailPrediction).filter_by(message_id=message_id).order_by(EmailPrediction.id.desc()).first()
    if not row: raise HTTPException(404,"Decision not found")
    return {"category":row.category,"intent":row.intent,"priority":row.priority,"action":row.action,"decision":row.decision,"confidence":row.confidence,"raw":row.raw_result}
@app.post("/emails/{message_id}/feedback")
def feedback(message_id:str,payload:dict,db:Session=Depends(get_db)):
    if not db.query(EmailMessage).filter_by(gmail_message_id=message_id).first(): raise HTTPException(404,"Email not found")
    pred=db.query(EmailPrediction).filter_by(message_id=message_id).order_by(EmailPrediction.id.desc()).first()
    row=EmailFeedback(message_id=message_id,prediction_id=pred.id if pred else None,predicted_category=pred.category if pred else None,corrected_category=payload.get("category"),predicted_priority=pred.priority if pred else None,corrected_priority=payload.get("priority"),predicted_action=pred.action if pred else None,corrected_action=payload.get("action"))
    db.add(row);db.commit();return {"status":"feedback_saved"}
@app.post("/reminders/{message_id}/confirm")
def confirm_reminder(message_id:str,payload:dict,db:Session=Depends(get_db)):
    row=db.query(EmailReminder).filter_by(message_id=message_id).first()
    if not row: raise HTTPException(404,"Reminder not found")
    if payload.get("cancel"):
        if row.calendar_event_id:
            calendar_service().events().delete(calendarId=settings.google_calendar_id,eventId=row.calendar_event_id).execute()
        row.status="CANCELLED";db.commit();return {"status":row.status}
    row.status="CONFIRMED";db.commit();return {"status":row.status,"event_id":row.calendar_event_id}
