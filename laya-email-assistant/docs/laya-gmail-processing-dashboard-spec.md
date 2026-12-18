# Laya Gmail Assistant — Processing Dashboard Specification

**Deployment:** Windows local machine, terminal-based startup, no Docker or OpenShift  
**Backend:** Python / FastAPI  
**Database:** SQLite  
**Integrations:** Gmail API and Google Calendar API  
**AI runtime:** Ollama (Laya, optional generative SLM fallback)

## 1. Objective

Add a local web dashboard to the existing Laya Gmail Assistant so the user can see which Gmail messages were fetched and processed, what category and priority the AI assigned, which Gmail labels were applied, whether a Google Calendar event was created, and why any operation failed.

The dashboard is an operational view over the existing FastAPI application and SQLite database. It must not require Docker, Kubernetes or OpenShift.

## 2. Scope

### In scope

- Processing summary and counts.
- Searchable and filterable processed-email list.
- Email detail view.
- AI analysis display.
- Gmail label operation status.
- Calendar event operation status and event link.
- Processing timeline and attempt history.
- Independent retry of failed Gmail label and Calendar operations.
- Manual Gmail synchronization.
- Automatic dashboard refresh.
- Local-only access and protection for operations that mutate data.

### Out of scope

- Sending emails.
- Automatically approving requests or transactions.
- Editing email contents.
- Replacing Gmail or Google Calendar interfaces.
- Multi-user access or remote hosting.
- Training or modifying Laya model weights.
- Docker or OpenShift deployment.

## 3. User experience

The dashboard should be the normal interface for daily use. Swagger at `/docs` remains available for API development and troubleshooting, not as the primary user interface.

### 3.1 Dashboard summary

Show summary cards for:
- Total emails fetched in the selected period.
- Emails successfully analyzed.
- Emails with Gmail labels successfully applied.
- Calendar events created or updated.
- Emails awaiting human review.
- Failed processing, label or Calendar operations.

Counts must be calculated from persisted database records, not hard-coded or inferred only from Gmail label counts.

### 3.2 Processed-email table

| Column | Description |
|---|---|
| Received at | Gmail message received timestamp |
| Sender | Sender address or display name |
| Subject | Email subject |
| Category | AI-assigned primary category |
| Priority | LOW, MEDIUM, HIGH or CRITICAL |
| Action required | Yes / No |
| Deadline | Extracted deadline, if any |
| Analysis status | PENDING, COMPLETED, FAILED or REVIEW_REQUIRED |
| Gmail label status | APPLIED, PARTIAL, FAILED or NOT_REQUIRED |
| Calendar status | CREATED, UPDATED, SKIPPED, FAILED or NOT_REQUIRED |

The subject should open the email detail view. Provide an “Open in Gmail” link when a valid Gmail URL can be constructed from a known message ID.

### 3.3 Filters and search

Provide filters for:
- Date range.
- Sender.
- Subject text.
- Category.
- Priority.
- Analysis status.
- Gmail label status.
- Calendar status.
- Action required.
- Calendar event created.
- Human review required.

Provide text search across sender and subject. Use pagination and stable ordering by received timestamp.

### 3.4 Email detail view

Display:

**Email metadata**
- Sender, recipients, subject and received time.
- Gmail message ID and thread ID (technical details may be collapsed).
- Open-in-Gmail link, when available.

**AI analysis**
- Category and optional secondary categories.
- Priority.
- Action required.
- Action description.
- Owner, if extracted.
- Deadline and deadline source (`EXPLICIT`, `INFERRED`, `UNKNOWN`).
- Model name and model version/tag, if known.
- Confidence value, with a note that it is not necessarily a calibrated probability.
- Human-review reason, if applicable.

**Gmail labels**
- Desired label name.
- Gmail label ID, if returned by Gmail.
- Operation status.
- Applied timestamp.
- Error summary, if failed.

**Calendar**
- Event title.
- Start and end time.
- Google event ID.
- Event status.
- Calendar event link, if returned by Google.
- Whether the date was explicit or inferred.
- Notification/reminder configuration.
- Error summary, if failed.

**Processing timeline**
- Email fetched.
- Preprocessing completed.
- AI analysis started/completed/failed.
- Gmail label operation started/completed/failed.
- Calendar operation started/completed/failed/skipped.
- Retry attempts and user-triggered actions.

Never expose OAuth tokens, refresh tokens or client secrets in the UI or API responses.

## 4. Status model

Keep analysis, Gmail labels and Calendar operations as separate statuses. A successful AI analysis must not be reported as a fully successful email if subsequent operations failed.

### 4.1 Analysis status

| Status | Meaning |
|---|---|
| PENDING | Not yet analyzed |
| COMPLETED | Analysis persisted and schema validated |
| FAILED | Analysis failed |
| REVIEW_REQUIRED | Result needs user review |

### 4.2 Gmail label status

| Status | Meaning |
|---|---|
| PENDING | Label operation not attempted |
| APPLIED | All requested labels successfully applied |
| PARTIAL | Some labels applied and some failed |
| FAILED | Label operation failed |
| NOT_REQUIRED | No label operation was required |

### 4.3 Calendar status

| Status | Meaning |
|---|---|
| PENDING | Calendar operation not attempted |
| CREATED | Event successfully created |
| UPDATED | Existing event successfully updated |
| SKIPPED | Policy intentionally did not create an event |
| FAILED | Calendar operation failed |
| NOT_REQUIRED | No reminder was required |

Store operation result and error independently for each label and Calendar event. Do not overwrite a successful label result because a Calendar operation failed.

## 5. Processing history and audit trail

Create an append-only `processing_history` table.

Each record should contain:
- Unique history ID.
- Email database ID.
- Operation type.
- Operation status.
- Attempt number.
- Start timestamp.
- Completion timestamp.
- Model/provider information where relevant.
- Short result summary.
- Sanitized error code/message, if failed.
- Trigger source (`AUTOMATIC`, `MANUAL`, `RETRY`).

Suggested operation types:
- `GMAIL_FETCH`
- `PREPROCESS`
- `AI_ANALYSIS`
- `GMAIL_LABEL`
- `CALENDAR_CREATE`
- `CALENDAR_UPDATE`
- `CALENDAR_SKIP`
- `USER_RETRY`

History records must not contain full email bodies, OAuth credentials or sensitive personal content.

## 6. Database changes

Use SQLite and SQLAlchemy. Reuse existing `emails`, `email_analysis`, `email_labels` and `calendar_events` tables where possible. Add migrations rather than replacing existing data.

### 6.1 `processing_history`

| Field | Type / notes |
|---|---|
| `id` | Primary key |
| `email_id` | Foreign key to email |
| `operation_type` | String/enum |
| `status` | String/enum |
| `attempt_number` | Integer |
| `started_at` | UTC timestamp |
| `completed_at` | UTC timestamp, nullable |
| `trigger_source` | AUTOMATIC / MANUAL / RETRY |
| `model_name` | Nullable |
| `summary` | Sanitized short text |
| `error_code` | Nullable |
| `error_message` | Sanitized, nullable |

### 6.2 `email_labels`

Ensure one row can represent each email and desired Gmail label:
- `email_id`
- `label_name`
- `gmail_label_id`
- `status`
- `applied_at`
- `last_attempt_at`
- `error_code`
- `error_message`

Add a unique constraint on `(email_id, label_name)`.

### 6.3 `calendar_events`

Ensure the table can track:
- `email_id`
- `google_event_id`
- `event_title`
- `event_start`
- `event_end`
- `event_status`
- `event_url`
- `deadline_source`
- `created_at`
- `updated_at`
- `last_attempt_at`
- `error_code`
- `error_message`

Use a stable idempotency key so retries do not create duplicate Calendar events.

### 6.4 Data integrity

- Use foreign keys.
- Use transactions for related local updates.
- Store timestamps in UTC and convert to `Asia/Kolkata` for display by default.
- Add indexes for received date, category, priority and status fields used by dashboard filters.
- Avoid storing duplicate full email bodies unless required by existing application functionality and covered by a retention policy.

## 7. API specification

All endpoints are served by the existing FastAPI application.

### 7.1 Summary

`GET /dashboard/summary`

Optional query parameters: `from_date`, `to_date`.

Example response (illustrative):

```json
{
  "total_fetched": 125,
  "analysis_completed": 120,
  "labels_applied": 98,
  "calendar_created": 32,
  "review_required": 5,
  "failed_operations": 3
}
```

### 7.2 Email list

`GET /emails`

Query parameters:
- `page`
- `page_size`
- `search`
- `sender`
- `category`
- `priority`
- `analysis_status`
- `label_status`
- `calendar_status`
- `action_required`
- `from_date`
- `to_date`

Return paginated results and separate operation statuses.

### 7.3 Email detail

`GET /emails/{email_id}`

Return metadata, AI analysis and aggregated operation statuses.

### 7.4 Label operations

`GET /emails/{email_id}/labels`

Return each desired label, Gmail label ID, status, timestamps and sanitized error details.

### 7.5 Calendar operations

`GET /emails/{email_id}/events`

Return event details, status, event URL and sanitized error details.

### 7.6 Processing history

`GET /emails/{email_id}/history`

Return the chronological processing timeline and attempts.

### 7.7 Retry failed operations

`POST /emails/{email_id}/retry`

Request:

```json
{
  "operations": ["GMAIL_LABEL", "CALENDAR"]
}
```

Rules:
- Retry only failed or explicitly retryable operations.
- Do not rerun successful operations unnecessarily.
- Revalidate current email analysis and policy before retrying Calendar creation.
- Use idempotency protection.
- Return accepted operation statuses; do not report success until Google confirms the operation.

### 7.8 Manual synchronization

`POST /admin/sync`

Trigger Gmail synchronization. Return a job/run identifier and initial status. The dashboard should show synchronization progress or the last completed sync.

### 7.9 Health and runtime status

`GET /health`

Return application and database health without exposing secrets.

`GET /dashboard/status`

Return last Gmail sync time, Ollama availability, configured model name and scheduler status.

## 8. Frontend requirements

Use a lightweight local frontend:
- HTML.
- CSS / Bootstrap.
- JavaScript using `fetch()` to call FastAPI endpoints.

Recommended pages:
1. Dashboard overview.
2. Processed emails.
3. Email detail.
4. Failed operations.
5. Application status/settings (read-only initially).

UI requirements:
- Auto-refresh summary and list every 30 seconds, with visible last-refreshed time.
- Allow manual refresh.
- Show loading, empty and error states.
- Preserve filter selections while refreshing.
- Use pagination for large email histories.
- Clearly distinguish success, pending, skipped and failed states.
- Do not use color alone to communicate status.
- Show timestamps in the configured local timezone.

## 9. Retry and failure handling

Retry label and Calendar operations independently.

Examples:
- If analysis succeeds but label application fails, preserve analysis and retry labels only.
- If labels succeed but Calendar creation fails, preserve labels and retry Calendar only.
- If Calendar event creation succeeds but the local process crashes before persisting the result, reconcile using a stable event ID/idempotency strategy before attempting another insert.
- Handle expired OAuth credentials by surfacing a reauthorization instruction.
- Handle Gmail and Calendar API rate limits with bounded exponential backoff.
- Do not retry permanent permission or validation errors indefinitely.

Every retry must create a new `processing_history` entry.

## 10. Security and local access

- Bind the web server to `127.0.0.1` by default.
- Protect endpoints that trigger synchronization or retries with a local admin token or equivalent local protection.
- Do not expose the server to the LAN unless explicitly configured.
- Never return OAuth tokens, refresh tokens or client-secret contents.
- Sanitize error messages before displaying them.
- Escape email content; never render email HTML as trusted dashboard HTML.
- Treat email bodies as untrusted model input.
- Keep `secrets/`, token files, SQLite database and logs out of source control.
- Provide configurable retention and deletion of locally stored email content and processing history.

## 11. Performance and resource requirements

Target environment: Windows, 12 GB RAM, CPU-only.

- Dashboard queries must use pagination.
- Add indexes for commonly filtered columns.
- Avoid loading all email bodies into memory for dashboard rendering.
- Use one local inference request at a time initially.
- Do not invoke Ollama when a user opens the dashboard.
- Dashboard reads must not block the email sync worker for long periods.
- Use short SQLite transactions and configure a reasonable busy timeout.
- Set dashboard auto-refresh to 30 seconds by default and make it configurable.

## 12. Acceptance criteria

The feature is complete when:
1. Dashboard counts are derived from SQLite records.
2. Processed-email list displays category, priority and separate operation statuses.
3. User can filter by category, priority, date and operation status.
4. Email detail shows AI output and processing timeline.
5. Each Gmail label operation is individually visible.
6. Calendar event status and event link are visible when available.
7. Failed Gmail label operation can be retried without rerunning AI analysis.
8. Failed Calendar operation can be retried without duplicating an existing event.
9. Repeated Gmail synchronization does not create duplicate email or event records.
10. Dashboard correctly represents partial success.
11. OAuth secrets and full tokens never appear in dashboard responses or logs.
12. Application runs from Windows terminal without Docker or OpenShift.

### Proposed test scenarios

| Scenario | Expected result |
|---|---|
| Email analyzed and labeled; no action required | Analysis completed, label applied, Calendar skipped |
| Action email; label and event both succeed | Both operations show success |
| Label API fails; Calendar succeeds | Label failed, Calendar created |
| Labels succeed; Calendar API fails | Labels applied, Calendar failed |
| Retry failed label | Only label operation retried |
| Retry failed Calendar operation | Calendar retried with duplicate protection |
| Same Gmail message fetched again | Existing email reused; no duplicate |
| User opens email detail | Timeline and operation history displayed |
| OAuth token expires | Clear authorization error; no false success |
| No emails match filters | Clear empty state |

AI accuracy targets belong to the separate AI evaluation specification, not this dashboard's operational acceptance tests.

## 13. Implementation plan

| Phase | Deliverable |
|---|---|
| 1 | Review existing SQLAlchemy models and add backward-compatible migration |
| 2 | Persist per-operation statuses and processing history |
| 3 | Implement dashboard summary and email-list APIs |
| 4 | Implement detail, labels, Calendar and history APIs |
| 5 | Implement retry and manual sync endpoints |
| 6 | Build local HTML/Bootstrap dashboard |
| 7 | Add filtering, pagination and auto-refresh |
| 8 | Add security, error handling and automated tests |
| 9 | Validate end-to-end with a test Gmail account and Calendar |

## 14. Design principles

- Keep analysis, Gmail labeling and Calendar event creation as separate operations.
- Persist every meaningful operation and retry.
- Treat Google API responses as the source of truth for whether a label or event was actually applied.
- Do not equate an AI decision with a completed external action.
- Make the dashboard read from local persisted state; do not call Ollama just to display records.
- Keep the application local-first and model-independent.
- Never automatically send emails, approve requests or execute financial/business transactions.

Add steps in README.md to start the application and open the dashboard.