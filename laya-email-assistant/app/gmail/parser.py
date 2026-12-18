import base64, re
from email.utils import parseaddr
from bs4 import BeautifulSoup
from datetime import datetime, timezone

def _decode(data):
    if not data: return ""
    data += "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
def _walk(part):
    mime = part.get("mimeType", "")
    data = part.get("body", {}).get("data")
    if data and mime == "text/plain": return _decode(data)
    if data and mime == "text/html": return BeautifulSoup(_decode(data), "html.parser").get_text(" ", strip=True)
    return "\n".join(filter(None, (_walk(p) for p in part.get("parts", []))))
def clean_body(text):
    text = re.split(r"\nOn .{5,200}wrote:\s*|\n-{2,}\s*Original Message\s*-{2,}", text, maxsplit=1)[0]
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:20000]
def parse_message(message):
    payload = message.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    _, sender = parseaddr(headers.get("from", ""))
    internal = message.get("internalDate")
    received = datetime.fromtimestamp(int(internal)/1000, tz=timezone.utc) if internal else datetime.now(timezone.utc)
    return {"message_id": message["id"], "thread_id": message.get("threadId", ""), "sender": sender, "subject": headers.get("subject", "(no subject)"), "body": clean_body(_walk(payload)), "received_at": received}
