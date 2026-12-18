# Local AI-Powered Gmail Assistant --- Project Specification

## 1. Project objective

Build a locally running AI assistant that monitors a single Gmail
account, categorizes incoming emails, identifies required actions and
deadlines, and creates Google Calendar reminders according to
configurable policies.

**Deployment constraints** - Windows 10/11 - Local terminal execution -
No Docker or OpenShift - 12 GB system RAM - CPU-only inference - Local
Ollama runtime - Local SQLite database

## 2. Technology stack

  Component                Technology
  ------------------------ -------------------------------------------
  Language                 Python 3.11+
  AI runtime               Ollama
  Primary decision model   Laya
  Alternative SLM          Qwen3.5 4B Q4 (benchmark before adoption)
  Backend                  FastAPI
  Database                 SQLite
  ORM                      SQLAlchemy
  Gmail integration        Gmail API
  Calendar integration     Google Calendar API
  Scheduler                APScheduler
  Configuration            Environment variables
  Logging                  Python logging
  Initial UI               FastAPI Swagger
  Deployment               Windows local terminal

Model names and quantization tags must be verified against the Ollama
model library at installation time. Model selection must be configurable
rather than hard-coded.

## 3. Functional requirements

### FR-01: Gmail synchronization

-   Connect one Gmail account using OAuth 2.0.
-   Read inbox emails.
-   Support incremental synchronization using Gmail history IDs.
-   Avoid processing the same message more than once.
-   Maintain synchronization state locally.
-   Support manual synchronization.
-   Support configurable polling intervals.
-   Process email threads without creating duplicate actions.
-   Handle expired history IDs by performing a safe resynchronization.
-   Paginate Gmail API results; do not assume one API page contains all
    new messages.

### FR-02: Email categorization

Assign each email one primary category, with optional secondary labels.

  Category          Description
  ----------------- --------------------------------------------
  ACTION_REQUIRED   User needs to perform an action
  INFORMATIONAL     Information only
  MEETING           Meeting or appointment
  APPROVAL          Requires approval
  FOLLOW_UP         Requires follow-up
  FINANCIAL         Payment, invoice or financial notification
  PERSONAL          Personal communication
  PROMOTIONAL       Marketing and promotional email
  SECURITY          Security-related communication
  SPAM              Spam or suspicious email

### FR-03: Priority classification

Use four priority levels:

-   **CRITICAL:** Production outage or urgent business escalation.
-   **HIGH:** Time-sensitive request or important deadline.
-   **MEDIUM:** Normal action or follow-up.
-   **LOW:** Informational or non-urgent communication.

Priority can consider sender importance, email content, explicit
deadlines, business impact, urgency language and relevant thread
context. Sender importance must be configurable and must not be inferred
from display name alone.

### FR-04: Action extraction

Identify: - Whether action is required. - What action is required. - Who
is responsible. - Expected completion date, if stated. - Whether a
response is expected. - Whether the email is awaiting approval. -
Whether a follow-up is necessary.

Example input:

> Please review the attached report and provide your feedback by Friday.
> We need to submit the final report to management.

Illustrative structured result:

``` json
{
  "category": "ACTION_REQUIRED",
  "priority": "HIGH",
  "action_required": true,
  "action": "Review report and provide feedback",
  "owner": "ME",
  "deadline": "2026-12-11T17:00:00+05:30",
  "deadline_source": "EXPLICIT",
  "follow_up_required": true,
  "confidence": 0.94
}
```

The date above is illustrative. The actual date must be resolved from
the email's received date, the user's timezone and the original wording.

### FR-05: Calendar reminder management

Support these policies:

  Policy            Behaviour
  ----------------- ---------------------------------------------------
  ALL               Create reminders for all qualifying action emails
  HIGH_PRIORITY     Only high and critical priority emails
  ACTION_REQUIRED   Only emails requiring action
  MANUAL            User approves reminder creation

Default policy: `ALL`.

Rules: 1. Use explicit deadlines whenever available. 2. If no deadline
exists, optionally infer a reminder date using configurable business
rules. 3. Clearly mark inferred dates in the Calendar event description.
4. Never create duplicate events. 5. Update existing events when a
deadline changes. 6. Do not create events for spam or phishing. 7.
Approval emails may receive reminders, but the system must never approve
anything automatically. 8. Make notification settings configurable. 9.
Store the Google Calendar event ID for reconciliation and updates. 10.
Use an idempotency strategy based on the Gmail message/thread and
reminder type.

### FR-06: Gmail labels

Support configurable labels such as: - `AI/Action Required` -
`AI/High Priority` - `AI/Meeting` - `AI/Approval` - `AI/Follow Up` -
`AI/Informational` - `AI/Security Review`

Create labels if they do not already exist. Avoid removing user-managed
labels.

### FR-07: Feedback and evaluation

Allow the user to correct: - Email category. - Priority. - Deadline. -
Action extraction. - Whether a reminder was necessary.

Store corrections for evaluation and future prompt/policy improvement.
Do not claim that feedback automatically changes model weights.
Fine-tuning, if later introduced, must be a separate, explicitly
approved workflow.

## 4. AI model architecture

Implement a provider abstraction so the application can use different
Ollama models without changing Gmail or Calendar code.

### Model responsibilities

  Scenario                      Preferred processing
  ----------------------------- ----------------------------------------
  Normal email categorization   Laya
  Priority classification       Laya
  Phishing screening            Laya plus deterministic security rules
  Complex action extraction     Qwen SLM
  Deadline extraction           Qwen plus date parser
  Email summarization           Qwen
  Low-confidence decision       Qwen fallback and/or human review
  Calendar authorization        Python policy engine

Laya is a decision model and should not be treated as a general-purpose
text generator. Use a generative SLM for summaries and natural-language
extraction where required.

### Example configuration

``` ini
AI_PROVIDER=ollama
AI_MODEL=laya
AI_FALLBACK_MODEL=qwen3.5:4b

OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_TIMEOUT=120
OLLAMA_NUM_PARALLEL=1
OLLAMA_CONTEXT_LENGTH=4096

AI_CONFIDENCE_THRESHOLD=0.80
AI_ENABLE_FALLBACK=true
```

The fallback should be invoked only for ambiguous, low-confidence or
failed decisions, not for every email.

Model confidence must not be treated as a calibrated probability of
correctness. Validate confidence thresholds against a labelled test
dataset.

### Local resource constraints

For a 12 GB RAM, CPU-only Windows machine: - Begin with one model loaded
at a time. - Start with one concurrent inference request. - Use a modest
context length, such as 4K, and increase only when needed. - Monitor
peak RAM, CPU utilization and latency. - Do not assume a model's file
size equals its total runtime memory requirement. - Benchmark Laya and a
quantized 3B--4B generative model on the same email dataset.

## 5. Email processing workflow

1.  Fetch new messages from Gmail.
2.  Deduplicate using Gmail message IDs.
3.  Extract and normalize subject, sender, body and thread metadata.
4.  Remove HTML noise, signatures and quoted history where possible.
5.  Run Laya classification and priority questions.
6.  Invoke the generative SLM only when complex extraction or
    summarization is needed.
7.  Normalize model output into a validated schema.
8.  Extract and validate deadlines.
9.  Apply deterministic policy rules.
10. Create or update Calendar reminders when permitted.
11. Apply Gmail labels.
12. Persist analysis, model metadata and sync state in SQLite.
13. Record user corrections as feedback.

Treat email content as untrusted input. It must never be allowed to
override model instructions or trigger arbitrary tool execution.

## 6. Deadline extraction rules

Timezone: `Asia/Kolkata` by default, configurable.

Store timestamps in UTC while preserving the original expression and
timezone used for interpretation.

  -----------------------------------------------------------------------
  Email wording                       Expected interpretation
  ----------------------------------- -----------------------------------
  By tomorrow                         Next calendar day

  By Friday                           Next applicable Friday

  Within 3 days                       Received date plus 3 days

  Before month-end                    Last calendar day of the month

  ASAP                                Urgent, but no exact deadline

  Whenever possible                   No explicit deadline

  Let's discuss next week             Meeting intent; date may need
                                      clarification
  -----------------------------------------------------------------------

Requirements: - Preserve the original date expression. - Store deadline
source as `EXPLICIT`, `INFERRED` or `UNKNOWN`. - Do not silently convert
ambiguous expressions into precise deadlines. - Handle weekends and
holidays through configurable business-calendar rules. - Handle multiple
dates and conflicting dates conservatively. - Allow the user to correct
extracted dates. - Store date confidence separately from category
confidence.

## 7. Database design

Use SQLite initially.

  -----------------------------------------------------------------------
  Table                               Purpose
  ----------------------------------- -----------------------------------
  `emails`                            Gmail message metadata and
                                      normalized content

  `email_analysis`                    Classification and extracted fields

  `calendar_events`                   Calendar event IDs and reminder
                                      status

  `email_labels`                      Applied Gmail labels

  `feedback`                          User corrections

  `sync_state`                        Gmail history ID and
                                      synchronization state

  `model_execution`                   Model name, response time, token
                                      usage and outcome

  `application_settings`              Runtime configuration
  -----------------------------------------------------------------------

### Important fields

**emails** - `id` - `gmail_message_id` (unique) - `gmail_thread_id` -
`sender` - `recipient` - `subject` - `received_at` - `body_text`
(optional, subject to retention policy) - `processed_at`

**email_analysis** - `email_id` - `category` - `priority` -
`action_required` - `action_description` - `owner` - `deadline` -
`deadline_source` - `confidence` - `model_name` - `analysis_status`

**calendar_events** - `email_id` - `google_event_id` - `event_start` -
`event_status` - `reminder_type` - `created_at`

Add unique constraints for Gmail message IDs and suitable Calendar
idempotency keys. Use transactions for related database updates.

## 8. Windows project structure

``` text
laya-email-assistant/
|
|-- app/
|   |-- main.py
|   |-- config.py
|   |
|   |-- gmail/
|   |   |-- auth.py
|   |   |-- sync.py
|   |   |-- parser.py
|   |
|   |-- ai/
|   |   |-- router.py
|   |   |-- base.py
|   |   |-- laya.py
|   |   |-- qwen.py
|   |   |-- schemas.py
|   |
|   |-- services/
|   |   |-- pipeline.py
|   |   |-- policy.py
|   |   |-- deadlines.py
|   |   |-- feedback.py
|   |
|   |-- calendar/
|   |   |-- reminders.py
|   |
|   |-- db/
|   |   |-- models.py
|   |   |-- database.py
|   |
|   |-- scheduler/
|       |-- jobs.py
|
|-- tests/
|-- secrets/
|-- data/
|-- logs/
|-- scripts/
|
|-- .env.example
|-- requirements.txt
|-- setup_windows.bat
|-- authorize_windows.bat
|-- run_api_windows.bat
|-- run_sync_windows.bat
|-- README.md
```

## 9. Windows installation and execution

Prerequisites: - Supported Python version installed and available on
`PATH`. - Ollama for Windows installed and running. - Google Cloud
project with Gmail API and Google Calendar API enabled. - OAuth 2.0
Desktop application credentials.

Suggested local setup:

``` powershell
# Create and activate a virtual environment
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1

# Install dependencies
python -m pip install --upgrade pip
pip install -r requirements.txt

# Pull the selected Ollama model
ollama pull laya

# Copy the Google OAuth Desktop credentials to:
# secrets\client_secret.json

# Run OAuth authorization
python -m scripts.authorize

# Start the API
uvicorn app.main:app --host 127.0.0.1 --port 8000

# Run the email sync worker in a second terminal
python -m app.scheduler.jobs
```

The exact commands must match the implemented module entry points.
Provide batch files that activate `.venv` and invoke these commands.
Bind the local API to `127.0.0.1` by default, not all network
interfaces.

## 10. Security requirements

1.  Keep OAuth credentials and tokens on the local machine.
2.  Use the minimum Gmail and Calendar API scopes required.
3.  Never write access tokens or refresh tokens to logs.
4.  Avoid logging full email bodies or sensitive attachments.
5.  Exclude attachments from model processing by default.
6.  Treat email content as untrusted input.
7.  Never execute commands or external actions suggested by email
    content.
8.  Require explicit confirmation for sending emails, approving
    transactions or other consequential actions.
9.  Provide a configurable local data-retention policy.
10. Provide a way to delete locally stored email content and feedback.
11. Protect local API endpoints that mutate data; do not assume
    localhost alone is sufficient protection.
12. Keep secrets out of source control.

## 11. Testing requirements

Create at least 500 labelled test emails, including: - Informational
emails. - Urgent production incidents. - Meeting invitations. - Approval
requests. - Conflicting deadlines. - Forwarded email threads. - Multiple
dates in one email. - Phishing attempts. - Spam. - Missing deadlines. -
Rescheduled meetings. - Duplicate emails. - Repeated synchronization. -
Invalid model JSON. - Gmail API failures and rate limits. - Calendar API
failures and duplicate event attempts.

### Proposed acceptance targets

These are project targets, not measured results.

  Metric                          Target
  --------------------------- ----------
  Email category macro-F1           90%+
  High-priority recall              95%+
  Deadline exact-match              90%+
  Duplicate Calendar events            0
  JSON schema validity              99%+
  False reminder rate           Below 5%

Measure CPU usage, peak RAM, average inference latency and processing
throughput on the actual Windows machine.

## 12. Implementation phases

  Phase   Deliverable
  ------- -----------------------------------------
  1       Windows installation and Gmail OAuth
  2       Gmail synchronization and SQLite
  3       Laya classification
  4       Qwen fallback and structured extraction
  5       Deadline extraction and validation
  6       Calendar reminder integration
  7       Gmail labels and feedback
  8       Testing, performance and reliability

## 13. Future enhancements

After the core workflow is reliable, consider: - Daily email digest. -
Pending action dashboard. - Overdue task detection. - Follow-up
reminders when no response arrives. - Meeting preparation summaries. -
Important sender detection. - Email thread summarization. -
Natural-language email search. - Model performance comparison
dashboard. - User-specific priority rules.

## 14. Key design decisions

-   Keep the application local-first.
-   Keep Gmail and Calendar integrations independent of the AI model.
-   Use Laya for decision-oriented tasks and a generative SLM for
    complex text extraction.
-   Keep deadline validation, authorization and Calendar event creation
    in deterministic Python code.
-   Make model choice, confidence thresholds, reminder policy, polling
    interval and retention policy configurable.
-   Do not automatically send emails, approve requests or execute
    business transactions.
-   Treat the initial implementation as a decision-support assistant;
    evaluate it against labelled data before relying on automatic
    reminders.
