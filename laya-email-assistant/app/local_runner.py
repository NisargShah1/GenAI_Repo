"""Local polling runner: no Redis, Celery, Docker, or cloud webhook required."""
import time
import logging
from app.config import settings
from app.db.database import SessionLocal, engine
from app.db.models import Base
from app.gmail.auth import gmail_service, calendar_service
from app.gmail.sync import sync_mailbox

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("local-runner")

def run_once():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        result = sync_mailbox(db, gmail_service(), calendar_service(), initial=False)
        log.info("Gmail sync completed: %s", result)
        return result
    finally:
        db.close()

if __name__ == "__main__":
    interval = max(60, settings.sync_interval_seconds)
    log.info("Local Gmail polling started; interval=%s seconds", interval)
    while True:
        try:
            run_once()
        except KeyboardInterrupt:
            log.info("Stopping local runner")
            break
        except Exception:
            log.exception("Sync failed; will retry on next cycle")
        time.sleep(interval)
