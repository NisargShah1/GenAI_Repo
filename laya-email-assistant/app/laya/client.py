import logging
import requests
from app.config import settings

log = logging.getLogger("laya-client")


class LayaClient:
    def __init__(self, session=None):
        self.session = session or requests.Session()

    def decide(self, state, questions):
        url = f"{settings.ollama_url.rstrip('/')}/v1/systemone"
        body_limits = [len(state.get("body") or ""), 1200, 400, 150]
        last_err = None

        for limit in body_limits:
            trimmed_state = dict(state)
            if limit < len(trimmed_state.get("body") or ""):
                trimmed_state["body"] = (trimmed_state.get("body") or "")[:limit]
                trimmed_state["previous_thread_snippets"] = ""

            payload = {
                "model": settings.laya_model,
                "state": trimmed_state,
                "questions": questions,
                "keep_alive": "15m",
                "options": {"num_ctx": 8192},
            }
            print(
                f"[LayaClient] POST {url} model={settings.laya_model} "
                f"from={trimmed_state.get('from', '')!r} "
                f"subject={trimmed_state.get('subject', '')!r} "
                f"body_chars={len(trimmed_state.get('body') or '')} "
                f"body={trimmed_state.get('body', '')!r} "
                f"questions={len(questions)}",
                flush=True,
            )
            log.info("Sending to Laya: state=%s", trimmed_state)
            response = self.session.post(url, json=payload, timeout=90)
            if response.ok:
                data = response.json()
                if "answers" not in data:
                    raise ValueError("Unexpected Laya response: missing answers")
                return data

            err_text = response.text[:300]
            last_err = requests.HTTPError(f"{response.status_code} {response.reason}: {err_text}", response=response)
            if response.status_code == 400 and "context length" in err_text.lower():
                print(f"[LayaClient] Context length exceeded at body_chars={len(trimmed_state.get('body') or '')}, retrying with shorter body...", flush=True)
                continue
            raise last_err

        raise last_err
