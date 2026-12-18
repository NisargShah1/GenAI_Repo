import base64
from app.gmail.parser import parse_message

def test_parse_plain_message():
    body=base64.urlsafe_b64encode(b"Please review by Friday.").decode().rstrip("=")
    msg={"id":"m1","threadId":"t1","internalDate":"1796428800000","payload":{"mimeType":"text/plain","headers":[{"name":"From","value":"Alice <alice@example.com>"},{"name":"Subject","value":"Review"}],"body":{"data":body}}}
    parsed=parse_message(msg)
    assert parsed["sender"]=="alice@example.com"
    assert parsed["subject"]=="Review"
    assert "Friday" in parsed["body"]
