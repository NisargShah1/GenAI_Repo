# Laya Gmail Assistant --- Feedback, Dataset & Model Training Implementation Specification

**Target:** Existing local Laya Gmail Assistant\
**Environment:** Windows 10/11, Python 3.11+, FastAPI, SQLAlchemy,
SQLite, Ollama\
**Constraints:** 12 GB RAM, CPU-only, local terminal, no
Docker/OpenShift\
**Integrations:** Gmail API and Google Calendar API

## 1. Objective

Extend the existing application with a controlled human-feedback and
model-improvement lifecycle. A user must be able to review predictions,
correct labels, save approved examples in SQLite, prepare reproducible
datasets, train an eligible model, evaluate candidates, version
artifacts, approve deployment and roll back.

**Critical rule:** Saving feedback must never automatically train a
model or modify model weights. Feedback, dataset preparation, training,
evaluation and deployment are distinct operations requiring explicit
user actions.

## 2. Preserve the existing application

Retain the existing Gmail synchronization, incremental Gmail history
IDs, duplicate prevention, labels, Calendar reminders, deadline rules,
FastAPI APIs, SQLite records and local-first deployment.

  Component                   Preserve
  --------------------------- --------------------------------
  Runtime                     Windows local terminal
  Python                      3.11+
  Backend                     FastAPI
  Database                    SQLite + SQLAlchemy
  AI inference                Ollama
  Primary decision model      Laya
  Optional generative model   Configurable local SLM
  Gmail/Calendar              Existing Google APIs and OAuth
  Scheduler                   APScheduler
  Hardware                    12 GB RAM, CPU-only
  Deployment                  No Docker or OpenShift

Keep provider abstraction so Gmail and Calendar code do not depend on a
particular model or training framework.

## 3. Mandatory Laya fine-tuning feasibility gate

The current application calls Laya through Ollama for inference. An
Ollama inference endpoint or installed model does **not** prove that its
original training checkpoint, tokenizer, training code or fine-tuning
recipe is available.

Before claiming Laya fine-tuning is supported, verify and document:

-   Exact Laya model identity and version.
-   Availability and provenance of original weights/checkpoint.
-   Architecture and tokenizer availability.
-   A supported training method for that exact architecture.
-   Model licence and permission to train/deploy.
-   A tested path to package and run the resulting artifact locally.

If these conditions cannot be established, do not expose a working
"Fine-tune Laya" action. Keep Laya as the baseline and train a separate
compatible model.

Support three strategy identifiers:

1.  `LAYA_FINETUNE` --- disabled until the feasibility gate passes.
2.  `CLASSIFIER` --- recommended first implementation: train a
    CPU-friendly text classifier from approved examples.
3.  `PRETRAINED_FINETUNE` --- optional later adapter for an accessible
    pretrained model after licence, weights, training stack and hardware
    requirements are verified.

A separately trained classifier must never be described as fine-tuned
Laya.

## 4. Functional requirements

### FR-01 Human review and field-level correction

For every processed email, display:

-   Sender, subject, received timestamp and Gmail identifiers.
-   Original model prediction and model version.
-   Category, priority and confidence/score.
-   Action-required flag, action description and owner.
-   Response-expected and follow-up flags.
-   Deadline, original date phrase and deadline source.
-   Gmail label and Calendar operation status.

Allow field-level editing without forcing the user to re-enter unchanged
values.

Supported target fields:

  -----------------------------------------------------------------------
  Field                               Values
  ----------------------------------- -----------------------------------
  Category                            ACTION_REQUIRED, INFORMATIONAL,
                                      MEETING, APPROVAL, FOLLOW_UP,
                                      FINANCIAL, PERSONAL, PROMOTIONAL,
                                      SECURITY, SPAM

  Priority                            CRITICAL, HIGH, MEDIUM, LOW

  Action required                     True / False

  Action description                  Text

  Owner                               ME, SENDER, OTHER, UNKNOWN or
                                      configured value

  Deadline                            Nullable timestamp

  Deadline source                     EXPLICIT, INFERRED, UNKNOWN

  Response expected                   True / False / Unknown

  Follow-up required                  True / False

  Reminder necessary                  True / False

  Secondary labels                    Configured categories
  -----------------------------------------------------------------------

Actions: **Accept prediction**, **Save correction**, **Reset unsaved
changes**, **Mark uncertain**, and **Reopen review**.

Require confirmation when changing previously approved feedback.
Preserve every revision.

### FR-02 Feedback provenance and approval

Each feedback record must contain:

-   Email ID and prediction ID.
-   Original prediction and corrected/confirmed target.
-   Fields changed.
-   Source: `ACCEPTED`, `CORRECTED`, `IMPORTED`, `ADMIN_LABELLED`.
-   Review status: `DRAFT`, `APPROVED`, `REJECTED`, `UNCERTAIN`,
    `SUPERSEDED`.
-   Reviewer/local user identifier where applicable.
-   Optional reason/comment.
-   Training eligibility and exclusion reason.
-   Created/updated timestamps and schema version.

Only `APPROVED` feedback is eligible for training by default. Exclude
DRAFT, REJECTED, UNCERTAIN and SUPERSEDED examples. Never treat
unreviewed model predictions as ground truth.

### FR-03 Dataset management

Provide a dataset page with totals for:

-   Stored emails, reviewed examples and approved examples.
-   Accepted predictions and corrected predictions.
-   Uncertain and excluded examples.
-   Per-category and per-priority counts.
-   Missing labels, duplicate warnings and date-range distribution.

Allow filtering by category, priority, review status, source and
received date. Allow manual exclusion/re-inclusion with a mandatory
reason and audit entry.

### FR-04 Immutable dataset snapshots

Training must consume an immutable snapshot, never a live query that can
change during a job.

Snapshot metadata must include:

-   Snapshot ID, name, creation timestamp and schema version.
-   Selection criteria and included/excluded feedback IDs.
-   Exclusion reasons, class distribution and example counts.
-   Split method, random seed and grouping key.
-   Content fingerprint/hash and validation warnings.

A snapshot cannot be edited after creation. Any change requires a new
snapshot.

### FR-05 Data validation, privacy and leakage prevention

Before training:

1.  Validate required fields and allowed labels.
2.  Normalize text encoding and whitespace.
3.  Mask or remove sensitive information not needed for the task.
4.  Exclude OAuth tokens, credentials, passwords, secrets and attachment
    contents.
5.  Detect exact duplicates and flag near-duplicates.
6.  Group related emails by Gmail thread or stable conversation key.
7.  Split by thread/group, not individual message, to prevent
    conversation leakage across train/test.
8.  Preserve a fixed, untouched test set.
9.  Report class imbalance and insufficient sample sizes.
10. Record every exclusion and its reason.

Do not silently discard examples. Do not use the final test set for
training or threshold tuning. If the dataset is too small, report the
limitation and use a documented development validation strategy.

### FR-06 Dataset export

Export to a configurable local directory such as:

`data/training/exports/<snapshot_id>/`

Support JSONL and CSV initially; add framework-specific formats through
adapters. Each export includes a manifest with snapshot ID, schema
version, format, example counts, label mapping, split counts,
preparation settings, timestamp and checksum.

Email-body export must be configurable and subject to retention/privacy
policy. Never export secrets.

### FR-07 Training job lifecycle

The user selects a snapshot and training adapter, reviews
configuration/resource estimates, confirms, then starts a background
job.

Statuses:

`QUEUED`, `VALIDATING`, `PREPARING`, `RUNNING`, `EVALUATING`,
`COMPLETED`, `FAILED`, `CANCELLED`.

Show progress, sanitized logs, metrics, output artifact and errors.
Support cancellation where safe. Persist all job metadata.

Training must run outside FastAPI request handlers and outside the Gmail
polling loop, preferably in a separate worker process. Default to one
concurrent training job. Training must not automatically start when
feedback is saved.

### FR-08 Evaluation and promotion

Evaluate each candidate against the same fixed holdout set and the
currently deployed baseline.

Report:

-   Macro-F1 and weighted-F1.
-   Per-class precision, recall and F1.
-   Confusion matrix.
-   High/critical priority recall.
-   False positives and false negatives.
-   Inference latency, CPU use and peak memory.
-   Task-specific metrics for extraction (for example, deadline
    exact-match).

Do not rely only on aggregate accuracy. Highlight regressions in
CRITICAL/HIGH and SECURITY classes. Promotion requires explicit user
approval and configurable acceptance thresholds. A failed candidate
remains unpromoted.

### FR-09 Model registry

Record each version's:

-   Version ID and display name.
-   Strategy and base model identity.
-   Training adapter/library versions and configuration.
-   Dataset snapshot ID.
-   Evaluation report and metrics.
-   Artifact path and checksum.
-   Created/approved/deployed timestamps.
-   Status: `CANDIDATE`, `APPROVED`, `DEPLOYED`, `RETIRED`, `FAILED`.

Never overwrite deployed artifacts. Store every candidate in its own
versioned directory.

### FR-10 Controlled deployment and rollback

Provide explicit approve, deploy and rollback actions. Deployment
sequence:

1.  Validate candidate metadata and artifact checksum.
2.  Load candidate in an isolated health-check step.
3.  Verify expected inference interface and output schema.
4.  Update active-model configuration atomically.
5.  Run a health check.
6.  If any step fails, restore the previous active model.

Keep the last known-good model available. Record every deployment and
rollback attempt.

### FR-11 Shadow evaluation and monitoring

Optional shadow mode runs the candidate on the same input while the
active model remains authoritative. Store candidate predictions
separately. Candidate outputs must not apply Gmail labels, create
Calendar events or trigger side effects.

Compare models when human feedback becomes available. Report drift
indicators and changing class distribution. Never automatically retrain
or deploy in response to drift.

### FR-12 Dashboard

Add a **Model Improvement** section to the existing dashboard:

1.  **Review Queue** --- pending predictions.
2.  **Feedback History** --- accepted, corrected, uncertain and
    superseded records.
3.  **Dataset** --- distribution, filters, quality warnings and
    snapshots.
4.  **Training Jobs** --- create, monitor, cancel and inspect jobs.
5.  **Evaluation** --- baseline/candidate comparison and confusion
    matrix.
6.  **Model Registry** --- candidates, deployed and retired versions.
7.  **Deployment History** --- approvals, deployments and rollbacks.

The existing email processing dashboard must continue to function.

## 5. Proposed architecture

``` text
Gmail API
   |
Existing Sync + Email Normalization
   |
Active Model Provider (Laya baseline)
   |
Prediction + Existing Policy/Calendar/Label Workflow
   |
SQLite: emails, predictions, model execution, history
   |
Local FastAPI Dashboard
   |
Human Review / Correction
   |
Feedback Service ---> SQLite feedback + revisions
   |
Dataset Service ---> Immutable Snapshot ---> Export/Preparation
   |
Training Adapter Interface
   |-- Laya adapter (disabled until verified)
   |-- Lightweight classifier adapter
   |-- Optional pretrained-model adapter
   |
Candidate Artifact
   |
Evaluation Service ---> Model Registry
   |
Explicit Approval ---> Deployment / Rollback
   |
Active Model Provider

Optional Shadow Evaluation: candidate inference only, no side effects.
```

Keep feedback, dataset, training, evaluation, registry and deployment as
separate services. Keep Gmail and Calendar integrations independent from
training internals.

## 6. SQLite schema additions

Use additive SQLAlchemy migrations. Inspect existing tables first and
extend them rather than creating duplicates or dropping data. Reuse
existing `emails`, `email_analysis`, `feedback`, `model_execution`,
`calendar_events`, `email_labels`, `sync_state` and
`application_settings` where appropriate.

### `model_predictions`

`id`, `email_id`, `model_version_id`, `prediction_json`,
`input_fingerprint`, `created_at`, `inference_ms`, `status`.

Stores immutable prediction outputs.

### `feedback`

`id`, `email_id`, `prediction_id`, `source`, `review_status`,
`corrected_json`, `changed_fields_json`, `reason`,
`eligible_for_training`, `exclusion_reason`, `created_at`, `updated_at`.

### `feedback_revisions`

`id`, `feedback_id`, `revision_number`, `previous_json`, `new_json`,
`change_reason`, `created_at`.

Append-only audit trail.

### `dataset_snapshots`

`id`, `name`, `schema_version`, `filter_json`, `manifest_json`,
`content_hash`, `artifact_directory`, `status`, `created_at`.

### `dataset_snapshot_items`

`id`, `snapshot_id`, `feedback_id`, `partition`, `item_hash`. Add a
unique constraint on `(snapshot_id, feedback_id)`.

### `training_jobs`

`id`, `snapshot_id`, `strategy`, `base_model`, `config_json`, `status`,
`progress`, `started_at`, `completed_at`, `log_path`, `error_summary`,
`candidate_model_version_id`.

### `model_versions`

`id`, `name`, `strategy`, `base_model`, `artifact_path`,
`artifact_hash`, `training_job_id`, `snapshot_id`, `evaluation_json`,
`status`, `created_at`, `approved_at`, `deployed_at`.

### `model_deployments`

`id`, `model_version_id`, `previous_model_version_id`, `action`,
`status`, `initiated_at`, `completed_at`, `result_summary`.

### `model_evaluations`

`id`, `model_version_id`, `snapshot_id`, `metrics_json`,
`comparison_json`, `passed`, `created_at`.

Database rules:

-   Use foreign keys, indexes and UTC timestamps.
-   Keep large model artifacts on disk, not SQLite BLOBs.
-   Use short SQLite write transactions.
-   Store paths relative to a configured data directory where possible.
-   Never store credentials or OAuth tokens in these tables.
-   Back up SQLite before migrations and deployments.
-   Provide retention and deletion for email bodies, feedback, exports
    and snapshots.

## 7. Canonical labelled-example format

Use a versioned canonical record, then let each training adapter map it
to its own input/target format.

``` json
{
  "schema_version": "1.0",
  "example_id": "feedback-123",
  "email_id": 456,
  "thread_group_id": "stable-thread-hash",
  "input": {
    "subject": "Production API is unavailable",
    "sender_domain": "example.com",
    "body_text": "The production API is returning errors..."
  },
  "target": {
    "category": "ACTION_REQUIRED",
    "priority": "CRITICAL",
    "action_required": true,
    "action_description": "Investigate production API outage",
    "owner": "ME",
    "deadline": null,
    "deadline_source": "UNKNOWN",
    "response_expected": true,
    "follow_up_required": true,
    "reminder_necessary": true
  },
  "provenance": {
    "feedback_source": "CORRECTED",
    "review_status": "APPROVED",
    "prediction_id": 789
  }
}
```

This is an illustrative interchange format. A category classifier should
train only on relevant fields. Action extraction, deadline extraction
and summarization are separate tasks with separate evaluation.

## 8. Training adapter interface

Create a provider-neutral interface, for example:

``` python
class TrainingAdapter:
    def validate_environment(self, config): ...
    def validate_dataset(self, snapshot_path, config): ...
    def estimate_resources(self, snapshot_path, config): ...
    def train(self, snapshot_path, output_dir, config, progress_callback): ...
    def evaluate(self, artifact_path, test_path, config): ...
    def package_artifact(self, output_dir, config): ...
```

Create a separate inference adapter/provider for loading a deployed
candidate.

Adapters must run in a worker process, consume immutable snapshot files
rather than open database sessions, write to a new artifact directory,
emit structured progress, sanitize logs, record dependency versions and
random seeds, and fail clearly when weights or hardware are unavailable.

Do not put training inside Gmail polling or FastAPI request execution.

## 9. Recommended first training implementation

Start with a lightweight CPU-friendly classifier for:

-   Primary email category.
-   Email priority.

A TF-IDF plus linear classifier is a reasonable first baseline to
benchmark. A compact encoder classifier may be evaluated later if CPU
and RAM measurements justify it.

Do not force this classifier to generate free-text action descriptions,
dates or summaries. Keep those tasks on their existing processing path
until a suitable separate training approach is implemented.

Compare the new classifier with Laya on the same labelled holdout data.
Route inference to the classifier only after measured quality and
latency justify doing so.

Laya fine-tuning stays disabled until the feasibility gate is passed.
Optional generative-model fine-tuning is a later phase; verify exact
weights, licence, architecture, training library and memory needs. Do
not promise multi-billion-parameter fine-tuning on 12 GB CPU-only
hardware.

## 10. API endpoints

Adapt names to the existing FastAPI router structure. Validate with
Pydantic and protect mutating operations.

### Review and feedback

  Method   Endpoint                            Purpose
  -------- ----------------------------------- ---------------------------------
  GET      `/review/queue`                     List emails awaiting review
  GET      `/emails/{email_id}/review`         Prediction and feedback details
  POST     `/emails/{email_id}/feedback`       Accept or correct prediction
  GET      `/feedback/{feedback_id}/history`   Revision history
  POST     `/feedback/{feedback_id}/approve`   Approve for dataset use
  POST     `/feedback/{feedback_id}/exclude`   Exclude with reason

### Dataset

  -------------------------------------------------------------------------------------------------------
  Method                  Endpoint                                                Purpose
  ----------------------- ------------------------------------------------------- -----------------------
  GET                     `/training/datasets/summary`                            Dataset statistics

  GET                     `/training/datasets/examples`                           Filter labelled
                                                                                  examples

  POST                    `/training/datasets/snapshots`                          Create immutable
                                                                                  snapshot

  GET                     `/training/datasets/snapshots`                          List snapshots

  GET                     `/training/datasets/snapshots/{snapshot_id}`            Snapshot detail

  POST                    `/training/datasets/snapshots/{snapshot_id}/validate`   Validate snapshot

  POST                    `/training/datasets/snapshots/{snapshot_id}/export`     Export data
  -------------------------------------------------------------------------------------------------------

### Training and evaluation

  Method   Endpoint                                Purpose
  -------- --------------------------------------- ------------------------------------
  GET      `/training/adapters`                    Available adapters and feasibility
  POST     `/training/jobs`                        Create/start confirmed job
  GET      `/training/jobs`                        List jobs
  GET      `/training/jobs/{job_id}`               Job status
  POST     `/training/jobs/{job_id}/cancel`        Cancel job
  GET      `/training/jobs/{job_id}/logs`          Sanitized logs
  POST     `/models/{model_version_id}/evaluate`   Evaluate candidate

### Registry and deployment

  ---------------------------------------------------------------------------------------
  Method                  Endpoint                                Purpose
  ----------------------- --------------------------------------- -----------------------
  GET                     `/models`                               List model versions

  GET                     `/models/{model_version_id}`            Model details

  POST                    `/models/{model_version_id}/approve`    Approve candidate

  POST                    `/models/{model_version_id}/deploy`     Deploy approved
                                                                  candidate

  POST                    `/models/{model_version_id}/rollback`   Roll back

  GET                     `/models/deployments`                   Deployment history

  GET                     `/models/active`                        Active model and health
  ---------------------------------------------------------------------------------------

Never expose arbitrary filesystem paths, secrets, raw environment
variables or stack traces in API responses.

## 11. Configuration

Example settings; adapt to the current settings class and validate on
the target machine.

``` ini
FEEDBACK_REQUIRE_APPROVAL=true
FEEDBACK_INCLUDE_ACCEPTED_PREDICTIONS=true
FEEDBACK_INCLUDE_CORRECTED_PREDICTIONS=true

TRAINING_DATA_DIR=data/training
TRAINING_EXPORT_DIR=data/training/exports
TRAINING_ARTIFACT_DIR=data/training/artifacts
TRAINING_MIN_EXAMPLES=100
TRAINING_TEST_SIZE=0.20
TRAINING_VALIDATION_SIZE=0.10
TRAINING_RANDOM_SEED=42
TRAINING_GROUP_BY_THREAD=true
TRAINING_DEDUPLICATE=true

TRAINING_ENABLED=true
TRAINING_MAX_CONCURRENT_JOBS=1
TRAINING_PAUSE_EMAIL_INFERENCE=true
TRAINING_WORKER_TIMEOUT_SECONDS=86400

MODEL_DEPLOYMENT_REQUIRE_APPROVAL=true
MODEL_SHADOW_MODE=false
MODEL_AUTO_DEPLOY=false

TRAINING_MAX_MEMORY_GB=6
TRAINING_CPU_WORKERS=2
```

These are illustrative defaults, not guaranteed resource estimates.
Validate them on the actual Windows machine. Memory settings are
guardrails, not guaranteed hard process limits. Keep `LAYA_FINETUNE`
disabled until verified.

## 12. Suggested project structure additions

Adapt to the actual repository; do not duplicate existing modules.

``` text
app/
  ai/
    training/
      base.py
      registry.py
      dataset.py
      evaluation.py
      deployment.py
      resource_check.py
      adapters/
        classifier.py
        laya_finetune.py
        pretrained_finetune.py
  services/
    feedback.py
    feedback_validation.py
    dataset_service.py
    training_service.py
    model_registry.py
    model_deployment.py
  api/
    review.py
    feedback.py
    training.py
    models.py
  workers/
    training_worker.py
  db/
    models.py
    migrations/

scripts/
  migrate_training_schema.py
  validate_training_environment.py
  export_training_dataset.py
  run_training_worker.py

data/
  training/
    exports/
    snapshots/
    artifacts/
    logs/
```

## 13. Security and privacy safeguards

1.  Keep data local unless the user explicitly configures otherwise.
2.  Never upload email data or model artifacts externally by default.
3.  Remove credentials, OAuth tokens and secrets from training data.
4.  Treat email text as untrusted and potentially prompt-injecting
    content.
5.  Exclude attachments by default.
6.  Provide retention/deletion for email content, feedback, exports and
    snapshots.
7.  Explain that deleting an email body does not automatically remove
    copies in exports or snapshots; provide controlled cleanup.
8.  Protect mutating endpoints even on localhost.
9.  Validate file paths and prevent path traversal.
10. Restrict worker commands to predefined adapters.
11. Sanitize logs and errors.
12. Verify artifact checksums before deployment.
13. Back up SQLite and active model configuration before
    migrations/deployment.
14. Never auto-deploy a candidate.
15. Shadow mode must have no Gmail or Calendar side effects.
16. Keep a last-known-good model for rollback.

## 14. Testing plan

### Feedback

-   Accept unchanged prediction.
-   Correct one field and multiple fields.
-   Correct deadline and source.
-   Mark uncertain.
-   Revise approved feedback.
-   Verify append-only history.
-   Verify unapproved examples are excluded.

### Dataset

-   Empty dataset and single-class dataset.
-   Severe class imbalance.
-   Exact and near duplicates.
-   Same thread across records.
-   Missing subject/body/labels.
-   Invalid labels.
-   Sensitive-data masking.
-   Snapshot immutability.
-   Export manifest and checksum.

### Training

-   Adapter unavailable.
-   Missing checkpoint.
-   Unsupported Laya training.
-   Invalid configuration or insufficient data.
-   Worker crash and cancellation.
-   Resource guardrails.
-   Concurrent job rejection.
-   Missing/corrupt artifact.

### Evaluation

-   Candidate better/worse than baseline.
-   Aggregate metric improves while CRITICAL recall regresses.
-   Missing class in test set.
-   Repeatable metrics on fixed test data.
-   Promotion blocked when thresholds fail.

### Deployment

-   Approval required.
-   Invalid checksum.
-   Candidate load/health-check failure.
-   Successful deployment and rollback.
-   Restart preserves active model.
-   Shadow mode has no side effects.

## 15. Acceptance criteria

The feature is complete when:

1.  User can review predictions and correct fields individually.
2.  Feedback and revisions are persisted in SQLite.
3.  Unapproved/uncertain examples cannot silently enter training.
4.  Dataset statistics and class distribution are visible.
5.  Immutable snapshots and manifests can be created and inspected.
6.  Splits prevent thread-level leakage.
7.  Adapter validates environment before training.
8.  Training runs outside API requests and Gmail polling.
9.  Candidate is compared with baseline on a fixed holdout set.
10. Per-class regressions are visible.
11. Candidate artifacts are versioned and never overwrite deployed
    artifacts.
12. Deployment requires explicit approval.
13. Failed deployment restores the previous model.
14. Shadow mode has no Gmail/Calendar side effects.
15. Existing email workflows continue to work.
16. The system never claims Laya was fine-tuned unless its exact
    checkpoint and training procedure were used and recorded.

All performance targets are goals until measured on the user's own
labelled data. Existing project targets such as category macro-F1 and
high-priority recall must not be presented as achieved results without
evaluation.

## 16. Implementation phases

### Phase 1 --- Repository inspection and safety

Inspect actual SQLAlchemy models, feedback code, API routes, dashboard,
Ollama Laya endpoint contract and migration approach. Back up SQLite and
add regression tests for Gmail processing.

**Deliverable:** Baseline architecture and additive migration plan.

### Phase 2 --- Human review

Implement field-level correction, provenance, revision history,
approval/uncertain/exclusion states. Confirm feedback save does not
trigger training.

**Deliverable:** Working review and feedback workflow.

### Phase 3 --- Dataset lifecycle

Implement dataset statistics, validation, deduplication, thread-aware
splitting, immutable snapshots and exports.

**Deliverable:** Reproducible labelled dataset.

### Phase 4 --- First training adapter

Implement a CPU-friendly classifier, environment/resource validation,
separate worker process, job status and artifact metadata.

**Deliverable:** Candidate classifier trained from approved feedback.

### Phase 5 --- Evaluation and registry

Implement fixed holdout evaluation, baseline comparison, per-class
metrics, confusion matrix and version registry.

**Deliverable:** Reproducible evaluation and versioning.

### Phase 6 --- Deployment and rollback

Implement explicit approval, atomic active-model switching, health
checks, rollback and optional shadow mode.

**Deliverable:** Controlled model lifecycle.

### Phase 7 --- Laya feasibility

Verify checkpoint, licence, architecture and supported training recipe.
Prototype independently and benchmark CPU, RAM and runtime
compatibility. Enable only if all checks pass.

**Deliverable:** Evidence-based enable/reject decision for Laya
fine-tuning.

### Phase 8 --- Hardening

Test migrations, privacy, recovery, resource use, restarts and
backup/restore. Document Windows commands and troubleshooting.

**Deliverable:** Reliable local implementation.

## 17. Windows operator workflow

1.  Start Ollama.
2.  Start the existing FastAPI dashboard and Gmail sync worker.
3.  Review incoming predictions.
4.  Accept or correct them.
5.  Periodically inspect dataset quality and class balance.
6.  Create an immutable snapshot.
7.  Validate the selected training adapter and resource estimate.
8.  Start a training job manually.
9.  Inspect evaluation results.
10. Approve and deploy only if checks pass.
11. Monitor and roll back if necessary.

Training is an occasional maintenance task, not part of every
five-minute Gmail polling cycle.

## 18. Instructions to the implementation developer

-   Inspect the real repository before editing; the proposed structure
    may differ from the current code.
-   Do not overwrite working Gmail OAuth, sync, labels or Calendar
    logic.
-   Do not drop/recreate existing database tables; use additive
    migrations.
-   Preserve email records and Gmail history IDs.
-   Follow existing dependency/configuration conventions.
-   Keep optional ML dependencies out of normal application startup.
-   Install training dependencies only for the selected adapter.
-   Keep Laya inference unchanged until a candidate passes tests.
-   Do not use the live mailbox as the only evaluation set.
-   Do not describe a prompt/policy change or separate classifier as
    Laya fine-tuning.
-   Add unit, integration and end-to-end tests.
-   Update README with setup, backup, migration, training, evaluation,
    deployment and rollback steps.

## Final design decision

Implement human feedback collection, SQLite-backed labelled data,
immutable dataset snapshots, a separate CPU-friendly classifier training
pipeline, evaluation, model registry, controlled deployment and rollback
as the core scope.

Keep direct Laya fine-tuning conditional. The current Ollama inference
setup does not establish that Laya's original weights or a supported
fine-tuning recipe are available. This distinction is required for
technical accuracy.
