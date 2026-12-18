# Local Gmail AI Assistant (Windows, no Docker)

A single-account, local Windows application that reads Gmail, classifies messages with Ollama Laya, applies Gmail labels, and creates Google Calendar reminders. It runs directly from Windows Terminal / PowerShell. No OpenShift, Docker, PostgreSQL, Redis, Celery, or cloud-hosted application server is required.

## Local architecture

- **Model:** Ollama running locally with `laya` (small decision model; CPU-friendly).
- **Application:** Python 3.11+ and FastAPI.
- **Database:** SQLite file at `data/email_assistant.db`.
- **Gmail and Calendar:** Google APIs using a local OAuth Desktop credential.
- **Scheduling:** A local Python polling process. It checks Gmail every 5 minutes by default; no Pub/Sub webhook is required.

The model makes classification decisions. Python validates policy and dates, prevents duplicate reminders, and calls Google Calendar. The application never sends replies or automatically approves business requests.

## 1. Install prerequisites

1. Install **Python 3.11 or 3.12 (64-bit)** and enable “Add Python to PATH”.
2. Install **Ollama for Windows** from <https://ollama.com/download/windows>.
3. Install Git only if you want to clone/manage the project; it is not required to run the ZIP.
4. In Google Cloud Console, create/select a project, enable **Gmail API** and **Google Calendar API**, configure the OAuth consent screen, and create an **OAuth Client ID → Desktop app**. Download the JSON file.

## 2. Set up Python

Extract the ZIP to a folder such as `C:\Users\<you>\Projects\laya-email-assistant`.

Double-click `setup_windows.bat`, or run these commands in PowerShell from the project folder:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
New-Item -ItemType Directory -Force secrets, data
```

If PowerShell blocks activation, use `cmd.exe` and run `setup_windows.bat`, or execute `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` in PowerShell.

## 3. Configure Ollama

Open Ollama (it runs as a Windows background application), then in a terminal:

```powershell
ollama pull laya
ollama list
```

The `.env` defaults to `OLLAMA_URL=http://localhost:11434` and `LAYA_MODEL=laya`. Keep only one model loaded and one inference request at a time on a 12 GB RAM CPU-only computer.

## 4. Configure Google OAuth

Copy the downloaded Google Desktop OAuth JSON to:

`secrets\client_secret.json`

Then run:

```powershell
.\.venv\Scripts\Activate.ps1
python -m scripts.authorize
```

A browser window opens. Sign in to the one Google account you want to use and grant the requested Gmail and Calendar permissions. The refresh token is saved to `secrets\token.json`. Keep both JSON files private; do not commit or share them.

If your OAuth consent screen is in Testing mode, add your Google account as a test user. Google may require reauthorization if OAuth scopes change.

## 5. Start the application

Open **three terminal windows** in the project folder:

**Terminal 1 — Ollama:** Usually already running as a Windows service/application. Verify:

```powershell
ollama list
```

**Terminal 2 — API:**

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 3 — Gmail sync loop:**

```powershell
.\.venv\Scripts\Activate.ps1
python -m app.local_runner
```

Or double-click `run_api_windows.bat` and `run_sync_windows.bat`. The first sync processes Inbox emails from the last 14 days (configurable). Later syncs use Gmail history to find new messages. Stop the sync loop with `Ctrl+C`.

Check the API at <http://127.0.0.1:8000/health> and interactive API docs at <http://127.0.0.1:8000/docs>.

### Open the Processing Dashboard

1. Ensure the API server is running (`run_api_windows.bat` or `uvicorn app.main:app --host 127.0.0.1 --port 8000`).
2. Open your browser and go to <http://127.0.0.1:8000/>.
3. Use **Overview** / **Processed Emails** / **Failed Operations** to inspect AI analysis, Gmail label status, Calendar events, and processing timelines.
4. Click **Sync Now** or **Retry** (when prompted, enter your `ADMIN_TOKEN` from `.env`).

### Feedback, Dataset &amp; Model Training (End-to-End)

1. **Give Feedback on Assessed Emails:**
   - Open any email in **Overview** or **Processed Emails** to open the **Email Detail** modal.
   - Under **Human Feedback & Correction**, either click **Accept Prediction** or edit the **Category**, **Priority**, **Action Description**, and **Reason**, then click **Save Correction & Approve**.
   - Alternatively, go to **Model Improvement → Review Queue** and click **Accept** on pending predictions.
   - Saving feedback records an append-only revision in SQLite and **never** automatically triggers training.

2. **Create an Immutable Dataset Snapshot:**
   - Go to **Model Improvement → Dataset & Snapshots** and click **Create Snapshot**.
   - Only `APPROVED` feedback examples are included. Sensitive tokens are masked, duplicates are removed, and emails are split by Gmail thread (`train` / `val` / `test`) to prevent data leakage.

3. **Train a Model (`CLASSIFIER`):**
   - Under **Model Improvement → Training Jobs**, click **Start Classifier Job** and enter the Snapshot ID.
   - Training runs in the background (outside API requests and Gmail polling) and evaluates the candidate on the holdout set, reporting `macro_f1`, `weighted_f1`, and per-class metrics.
   - Note: `LAYA_FINETUNE` remains disabled until original Laya weights, tokenizer, and a supported training recipe are verified.

4. **Approve, Deploy, and Roll Back:**
   - Under **Model Improvement → Model Registry & Deployments**, click **Approve** on a `CANDIDATE` model.
   - Click **Deploy** to verify the artifact checksum and atomically switch the active model.
   - If needed, click **Rollback** on a `RETIRED` model to restore the previous version.

### How Approve, Deploy, Storage &amp; Ollama Inference Work

- **Approve &amp; Deploy:**
  - **Approve** (`POST /models/{id}/approve`) transitions a `CANDIDATE` model in SQLite (`model_versions`) to `APPROVED`.
  - **Deploy** (`POST /models/{id}/deploy`) verifies the artifact's SHA-256 checksum, runs an isolated load/health check, marks any previously `DEPLOYED` model as `RETIRED`, sets the new model to `DEPLOYED`, and logs the change in `model_deployments`.
- **Where Models Are Stored:**
  - Versioned artifacts are stored on disk under `data/training/artifacts/job_<id>/` (configured by `TRAINING_ARTIFACT_DIR` in `.env`), e.g. `classifier_model.json`.
  - Model metadata, checksums, and evaluation metrics are stored in SQLite (`model_versions`).
- **How Ollama / Inference Works:**
  - The `CLASSIFIER` adapter produces a local Python/JSON artifact (`classifier_model.json`) that runs on CPU without Ollama.
  - Ollama continues to serve the baseline `laya` model at `OLLAMA_URL` (`http://localhost:11434/v1/systemone`). `LAYA_FINETUNE` is disabled until Laya's original weights, tokenizer, and fine-tuning recipe are verified.
  - If you later create or import a custom Ollama model (e.g. via `ollama create`), point the app to it by setting `LAYA_MODEL=<your-model-name>` in `.env`.

## 6. Configuration

Edit `.env`:

- `INITIAL_SYNC_DAYS=14` — look-back window for the first sync.
- `MAX_EMAILS_PER_SYNC=250` — maximum messages processed per cycle.
- `SYNC_INTERVAL_SECONDS=300` — polling interval (minimum 60 seconds).
- `CALENDAR_POLICY=all` — create reminders for actionable messages that pass policy checks. Use `confirm` if you want a more conservative workflow (confirmation workflow can be extended before enabling it).
- `DEFAULT_REMINDER_TIME=10:00` and `GOOGLE_TIMEZONE=Asia/Kolkata` — default time for inferred deadlines.
- `ADMIN_TOKEN` — change this from the sample value before using the local admin API.

Explicit deadlines are used when detected. If no deadline is detected for an actionable email, the app infers the next business day at 10:00 and marks it **INFERRED** in the Calendar event description. Review inferred reminders. Phishing and human-review cases do not automatically create reminders; approval requests can create a reminder to review, but are never approved automatically.

## 7. Manual sync / API

From PowerShell:

```powershell
$headers = @{ "X-Admin-Token" = "change-me-admin" }
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/admin/sync -Headers $headers
```

Useful endpoints:

- `GET /health`
- `POST /admin/sync` (requires `X-Admin-Token`)
- `GET /emails/{gmail_message_id}/decision`
- `POST /emails/{gmail_message_id}/feedback`
- `POST /reminders/{gmail_message_id}/confirm`

## Local data and privacy

- SQLite database: `data\email_assistant.db`
- Google OAuth credentials: `secrets\client_secret.json` and `secrets\token.json`
- Ollama inference is local. Gmail and Calendar API calls still communicate with Google, as required to read messages, apply labels and create events.
- Back up the `data` and `secrets` folders securely. Never upload OAuth tokens or real email data to public repositories.

## Local Laya Fine-Tuning &amp; Provider Routing

In addition to the built-in `CLASSIFIER` training job, the project includes a staged pipeline for fine-tuning the original Hugging Face Laya checkpoint (`convaiinnovations/laya`) on CPU and assessing Ollama compatibility (see `docs/laya-ollama-huggingface-finetuning-spec.md`):

- **Provider Routing (`app/laya/`):**
  - `LAYA_PROVIDER=ollama` (default) routes `AI_ANALYSIS` to Ollama (`OLLAMA_URL`).
  - `LAYA_PROVIDER=native` routes to a compatible local Laya runtime (`LAYA_NATIVE_URL=http://127.0.0.1:8001/v1/systemone`).
  - `MODEL_SHADOW_MODE=true` runs the secondary provider non-blockingly for comparison without triggering Gmail or Calendar actions.
- **Training &amp; Evaluation Scripts (`training/`):**
  - `python -m training.inspect_model --model-dir ./models/laya-base` — inspect local HF checkpoint architecture and licence.
  - `python -m training.export_snapshot` — export an immutable, SHA-256 checksummed feedback snapshot from SQLite.
  - `python -m training.validate_dataset --snapshot-dir <dir>` — validate schema, labels, and duplicates.
  - `python -m training.build_datasets --snapshot-dir <dir> --task priority` — build thread-grouped `train.csv` / `validation.csv` / `test.csv`.
  - `python -m training.train_laya --dataset-dir <dir> --dry-run` — CPU-safe training entrypoint.
  - `python -m training.evaluate_laya --predictions <jsonl>` &amp; `python -m training.compare_models --baseline <json> --candidate <json>` — compute accuracy, macro F1, critical recall, ECE, Brier score, and promotion gates.
  - `python -m training.test_ollama_compatibility --model-dir ./models/laya-base` — check whether the checkpoint architecture is supported by Ollama.
  - `python -m training.register_model` &amp; `python -m training.promote_model` — manage `models/registry.json` with rollback support.
- **Configuration Templates:** `configs/training.yaml` and `configs/inference.yaml`.

## Tests and limitations

Run `test_windows.bat` or install `requirements-dev.txt` and run `python -m pytest -q`. The unit tests cover parsing, policy gates, inferred business-day scheduling and deterministic Calendar event IDs. Live Gmail, Calendar and Ollama integration must be tested using your own Google account and local Ollama service.

This is a single-user local starter project, not a hardened multi-user service. Gmail's initial query is bounded by `MAX_EMAILS_PER_SYNC`; the current first-sync implementation processes one Gmail list page, so increase/paginate it before using it as a full mailbox archive. Attachments are not processed. Feedback is stored for evaluation; it does not fine-tune Laya's model weights.
