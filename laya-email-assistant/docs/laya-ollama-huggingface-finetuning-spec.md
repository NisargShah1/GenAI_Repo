# Technical Specification: Local Laya Fine-Tuning with Hugging Face and Ollama Compatibility Assessment

**Document version:** 1.0\
**Date:** 6 December 2026\
**Project:** Laya Gmail Assistant\
**Target environment:** Windows, Python, CPU-only, 12 GB RAM\
**Primary objective:** Fine-tune the original Laya decision model using
approved Gmail feedback snapshots, then determine whether the resulting
model can be served by Ollama.\
**Status:** Proposed implementation specification

------------------------------------------------------------------------

## 1. Executive summary

This specification describes a local training and deployment workflow
for the original Laya model used by the Laya Gmail Assistant.

The design separates three concerns:

1.  **Training:** Obtain the original, trainable Laya checkpoint and
    fine-tune it using a supported Laya training implementation or a
    verified custom training implementation.
2.  **Evaluation:** Compare the fine-tuned checkpoint with the original
    model using held-out Gmail examples, including classification
    quality and probability calibration.
3.  **Inference and deployment:** Keep the existing Ollama-hosted Laya
    model available as the baseline. Test whether the fine-tuned Laya
    artifact can be converted to and loaded by Ollama. Do not assume
    compatibility.

Ollama is an inference/runtime component, not the training engine in
this design. Hugging Face provides model distribution and may provide
model-loading/training components, but the exact Laya architecture,
model class, decision heads, loss function, and checkpoint format must
be verified before selecting a training implementation.

**Critical compatibility statement:** Ollama's documented adapter-import
workflow does not establish support for ModernBERT/Laya. The project
must include an explicit compatibility proof-of-concept before
committing to Ollama as the serving runtime for the fine-tuned
checkpoint.

------------------------------------------------------------------------

## 2. Goals and non-goals

### 2.1 Goals

-   Fine-tune the original Laya model, not silently replace it with an
    unrelated classifier.
-   Use immutable, versioned snapshots of human-approved Gmail feedback.
-   Preserve Laya's decision-model semantics, including question
    definitions, answer types, option scoring, and calibration
    behaviour.
-   Start with a small, CPU-feasible experiment on the user's Windows
    machine.
-   Evaluate the fine-tuned model against the original baseline.
-   Keep the current Ollama deployment working as a fallback.
-   Establish whether the fine-tuned model can be served locally through
    Ollama or must use a separate compatible local runtime.
-   Provide reproducible training runs, metrics, model versioning, and
    rollback.

### 2.2 Non-goals

-   Training a general-purpose generative chatbot.
-   Converting Laya into a causal language model.
-   Assuming that an Ollama model blob contains a complete, directly
    reusable Hugging Face training checkpoint.
-   Assuming that any Hugging Face adapter can be imported into Ollama.
-   Automatically training on unreviewed model predictions.
-   Deploying a fine-tuned model without evaluation and explicit
    promotion.

------------------------------------------------------------------------

## 3. Current environment and constraints

  -----------------------------------------------------------------------
  Area                                Current constraint
  ----------------------------------- -----------------------------------
  Operating system                    Windows

  Application language                Python

  Existing inference                  Ollama local service

  Existing model                      Laya

  Training hardware                   CPU only

  System memory                       12 GB RAM

  GPU                                 Not available

  Feedback storage                    SQLite

  Training data                       Versioned snapshots exported from
                                      Gmail feedback

  Deployment requirement              Prefer local inference; Ollama
                                      compatibility is desirable but
                                      unproven
  -----------------------------------------------------------------------

### 3.1 Resource implications

A 421M-parameter model can be demanding on a 12 GB CPU-only machine,
particularly when the base model, optimizer state, gradients, training
batches, Windows processes, and Ollama are competing for memory.

The first experiment must be deliberately small. Do not promise that
full fine-tuning, LoRA, or QLoRA will fit until measured with the exact
model implementation.

Recommended operational safeguards:

-   Stop Ollama during training to free memory.
-   Start with a small dataset and one short training run.
-   Use a small batch size supported by the training implementation.
-   Monitor process memory and system commit usage.
-   Keep checkpoints and datasets on local SSD storage.
-   Avoid concurrent training jobs.
-   Do not start with QLoRA. First validate the native Laya training
    path and an ordinary LoRA experiment if supported.

------------------------------------------------------------------------

## 4. Architecture overview

``` text
                 Gmail messages and user corrections
                                |
                                v
                       Existing Gmail app
                                |
                                v
                       SQLite feedback store
                                |
                                v
                     Snapshot exporter/validator
                                |
                                v
                   Immutable training snapshot
                                |
                                v
                  Laya training/data preparation
                                |
                                v
                 Original Laya checkpoint (HF)
                                |
                                v
                   Fine-tuning experiment
                                |
                                v
                    Evaluation and comparison
                                |
                  +-------------+-------------+
                  |                           |
                  v                           v
          Fine-tuned checkpoint       Evaluation reports
                  |
                  v
          Compatibility test
                  |
          +-------+---------+
          |                 |
          v                 v
   Ollama import       Laya-compatible
   if proven           local runtime
          |                 |
          +--------+--------+
                   |
                   v
           Application endpoint
                   |
                   v
           Shadow test / promotion
```

### 4.1 Component responsibilities

  -----------------------------------------------------------------------
  Component                           Responsibility
  ----------------------------------- -----------------------------------
  Gmail application                   Collect emails and user corrections

  SQLite                              Store feedback and provenance

  Snapshot exporter                   Produce immutable training data

  Dataset validator                   Validate labels, duplicates,
                                      splits, and schema

  Hugging Face Hub/download tooling   Retrieve the original model
                                      checkpoint

  Laya training implementation        Train the original decision model
                                      using its supported objective

  Evaluation module                   Compare baseline and candidate
                                      models

  Model registry                      Record artifacts, datasets,
                                      metrics, and status

  Compatibility test                  Verify whether Ollama can load the
                                      candidate

  Inference adapter                   Route requests to the active local
                                      model runtime

  Promotion controller                Enable, monitor, and roll back
                                      model versions
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 5. Model acquisition and architecture verification

### 5.1 Do not train from the Ollama blob

The installed Ollama model is currently the inference baseline. It must
not be treated as the source of trainable weights unless the exact model
format and architecture are proven recoverable.

Obtain the original Laya checkpoint from its official model distribution
location, subject to its current licence and access terms.

Example download command (verify the repository identifier and current
instructions before running):

``` powershell
python -m pip install --upgrade huggingface_hub
hf download convaiinnovations/laya --local-dir .\models\laya-base
```

### 5.2 Mandatory architecture inspection

Before training, produce an architecture inspection report containing:

-   Exact model repository and revision/commit.
-   Model configuration and model class.
-   Encoder architecture and dimensions.
-   Decision transformer/head structure.
-   Supported question and answer types.
-   Tokenizer and preprocessing requirements.
-   Forward-pass input and output signatures.
-   Loss function used by the official training implementation.
-   Checkpoint save/load format.
-   Licence for the model weights and training dependencies.
-   Whether the official training package supports CPU on Windows.

Do not assume that a generic `AutoModelForSequenceClassification`
wrapper is equivalent to Laya. Do not replace or omit the decision
heads.

### 5.3 Training implementation selection

Preferred order:

1.  Use the official Laya training implementation if its current
    documentation and package support the required training task and
    Windows CPU execution.
2.  If the official trainer is insufficient, use the original Laya
    source/model class and implement a custom PyTorch training loop that
    preserves the native input/output contract and objective.
3.  Use Hugging Face Transformers and PEFT only after verifying that the
    actual Laya model class can be loaded and that the intended layers
    can be adapted.
4.  Treat QLoRA as a later experiment. It is not the initial
    implementation path for this CPU-only machine.

The team must verify the current command syntax and data schema using
the installed package's `--help` output. Do not copy unverified CLI
flags or assume an example CSV schema is accepted by every Laya training
version.

------------------------------------------------------------------------

## 6. Feedback data and snapshot design

### 6.1 Data principles

Only human-approved corrections should be treated as gold labels. Model
predictions may be retained as provenance or weak labels, but must not
silently become ground truth.

Each training record should include, where available:

-   Stable feedback record ID.
-   Email/message identifier or privacy-preserving reference.
-   Thread identifier or privacy-preserving thread key.
-   Subject.
-   Sanitized body text.
-   Question/task identifier.
-   Original model prediction.
-   User-corrected answer.
-   Whether the correction was explicitly confirmed.
-   Feedback timestamp.
-   Source snapshot ID.
-   Data processing version.

Avoid exporting unnecessary personal data, attachments, signatures,
quoted email chains, access tokens, or OAuth credentials.

### 6.2 Snapshot immutability

Each export creates a new snapshot directory. Never overwrite a snapshot
used by a completed training run.

Example:

``` text
data/
  training/
    snapshots/
      snapshot_2026-12-06_001/
        manifest.json
        records.jsonl
        validation_report.json
        checksums.sha256
    datasets/
      snapshot_2026-12-06_001/
        priority/
          train.csv
          validation.csv
          test.csv
        category/
          train.csv
          validation.csv
          test.csv
        action_required/
          train.csv
          validation.csv
          test.csv
        reminder_required/
          train.csv
          validation.csv
          test.csv
```

### 6.3 Snapshot manifest

Example:

``` json
{
  "snapshot_id": "snapshot_2026-12-06_001",
  "created_at": "2026-12-06T00:00:00Z",
  "source": "sqlite_feedback",
  "record_count": 450,
  "confirmed_record_count": 420,
  "schema_version": "1.0",
  "exporter_version": "1.0.0",
  "text_preprocessor_version": "1.0.0",
  "split_strategy": "thread_grouped",
  "label_policy_version": "1.0"
}
```

The actual timestamp must be generated by the exporter. Counts and
versions must be measured, not hard-coded.

### 6.4 Dataset splitting

-   Split by email thread, not by individual message, to prevent thread
    leakage.
-   Keep near-duplicates in the same split.
-   Use train, validation, and test partitions.
-   Freeze the test set for final comparisons.
-   Record split membership in the manifest.
-   Check class distribution in every split.
-   If the dataset is too small for a reliable independent test set,
    report that limitation and use repeated grouped cross-validation as
    an additional estimate.

### 6.5 Separate tasks

Start with one task: priority classification.

After that pipeline is validated, add:

  -----------------------------------------------------------------------
  Task                    Example labels          Output type
  ----------------------- ----------------------- -----------------------
  Priority                CRITICAL, HIGH, MEDIUM, Choice
                          LOW                     

  Category                ACTION_REQUIRED,        Choice
                          INFORMATIONAL, MEETING, 
                          REPORT                  

  Action required         YES, NO                 Noul/boolean-style
                                                  decision, according to
                                                  Laya's schema

  Reminder required       YES, NO                 Noul/boolean-style
                                                  decision, according to
                                                  Laya's schema

  Deadline urgency        Defined score scale     Score
  -----------------------------------------------------------------------

Use the exact answer types supported by the installed Laya version. Do
not invent new type names.

------------------------------------------------------------------------

## 7. Training plan

### 7.1 Experiment 0: baseline

Before training:

1.  Load the original checkpoint using the official Laya Python runtime.
2.  Run it against the frozen validation and test sets.
3.  Save predictions and probability outputs.
4.  Calculate baseline metrics.
5.  Record runtime, peak memory, and failures.

The existing Ollama model can be tested as a separate baseline, but
compare equivalent model versions and equivalent preprocessing.

### 7.2 Experiment 1: native Laya training

Use the official Laya trainer if available and compatible.

-   Start from the original checkpoint.
-   Use the official data schema and objective.
-   Use CPU mode.
-   Begin with a small subset to validate the complete run.
-   Use one short run before attempting larger training.
-   Save logs and checkpoints outside the source tree.
-   Record all parameters and software versions.

### 7.3 Experiment 2: LoRA, only if supported

If the official model class and training path support PEFT:

-   Freeze the base encoder initially.
-   Select target modules only after inspecting the model's named
    modules.
-   Include the decision heads in training if required by the model's
    objective.
-   Verify that adapter checkpoints can be loaded by the Laya runtime.
-   Compare adapter training with the native trainer.

Do not assume common Llama target module names such as `q_proj` and
`v_proj` exist in ModernBERT. Discover the actual module names
programmatically.

### 7.4 Experiment 3: QLoRA feasibility

QLoRA is not a first-phase requirement.

Proceed only if all of the following are proven:

-   The exact Laya architecture is supported by the quantization
    backend.
-   The target layers can be quantized without breaking the forward
    pass.
-   The training implementation supports gradients through the required
    adapters and decision heads.
-   The resulting checkpoint can be loaded by the intended inference
    runtime.
-   CPU performance and memory usage are acceptable.

A 4-bit model representation alone does not make CPU QLoRA training
practical. Benchmark before investing in this path.

### 7.5 CPU training safeguards

Suggested initial operational limits, to be adjusted from measured
results:

  Setting                    Initial policy
  -------------------------- --------------------------------------------------
  Device                     CPU
  CPU threads                Start with 4; benchmark 4--6
  Concurrent training jobs   1
  Initial sample             Small representative subset
  Initial epochs             Minimum supported short run
  Batch size                 Smallest practical supported value
  Checkpointing              Save after each completed run/epoch if supported
  Ollama during training     Stop to free memory
  Monitoring                 RAM, commit, CPU, elapsed time, exceptions

These are starting safeguards, not guaranteed optimal training
hyperparameters.

------------------------------------------------------------------------

## 8. Evaluation and acceptance criteria

### 8.1 Metrics

For each task, report:

-   Accuracy.
-   Per-class precision, recall, and F1.
-   Macro F1.
-   Confusion matrix.
-   Calibration error (ECE), where meaningful.
-   Brier score, where appropriate for the output semantics.
-   Inference latency.
-   Peak memory.
-   Number of evaluated examples.
-   Confidence intervals or uncertainty estimates when sample size
    permits.

### 8.2 Gmail-specific risk checks

For priority classification, explicitly measure:

-   Recall for CRITICAL.
-   Precision for CRITICAL.
-   False negatives on urgent emails.
-   Confusion between HIGH and CRITICAL.
-   False positives that create excessive notifications.

For action/reminder decisions, measure false negatives separately
because missed follow-ups may be more costly than extra reminders.

### 8.3 Promotion gates

A candidate must not be promoted solely because overall accuracy
improved.

Promotion requires:

1.  No data leakage identified.
2.  No schema or inference-contract regression.
3.  Improvement on the chosen primary metric or a documented business
    justification.
4.  No unacceptable degradation in critical-class recall.
5.  Calibration assessed and documented.
6.  Runtime and memory within operational limits.
7.  A tested rollback path.

The numeric thresholds should be agreed after the baseline has been
measured. Do not invent thresholds before seeing the dataset
distribution.

------------------------------------------------------------------------

## 9. Ollama compatibility assessment

### 9.1 Required proof-of-concept

The project must answer this question before claiming Ollama deployment:

**Can the exact fine-tuned Laya checkpoint, including its decision heads
and required tokenizer/configuration, be converted to a format and
architecture that the installed Ollama version can load and execute
correctly?**

Test in this order:

1.  Identify the exact model architecture and checkpoint structure.
2.  Review the current Ollama import documentation for supported
    architectures and adapter formats.
3.  Check whether ModernBERT is supported by the installed Ollama
    version.
4.  Check whether the full Laya decision-model forward pass can be
    represented.
5.  Attempt conversion only if the architecture is supported.
6.  Load the converted model in an isolated Ollama model name.
7.  Compare its outputs with the native Laya runtime on a fixed test
    corpus.
8.  Verify output fields, option labels, scores, and probability
    behaviour.
9.  Record conversion loss, unsupported operations, and discrepancies.

### 9.2 Do not assume adapter import is enough

A generic Ollama `ADAPTER` declaration is not proof of Laya
compatibility. It is valid only when the adapter format, base
architecture, target modules, and runtime implementation match.

Likewise, converting encoder weights alone is insufficient if the Laya
decision layers or scoring protocol are missing.

### 9.3 Deployment outcomes

  -----------------------------------------------------------------------
  Outcome                             Action
  ----------------------------------- -----------------------------------
  Ollama fully supports the converted Use an isolated Ollama model name
  model and outputs match             for shadow testing

  Ollama loads weights but cannot     Do not promote; use native Laya
  reproduce Laya decisions            runtime

  Conversion is unsupported           Serve the candidate through a
                                      compatible local Laya runtime

  Native checkpoint cannot be loaded  Reject the candidate and fix
  after training                      training/export before deployment
  -----------------------------------------------------------------------

The existing Ollama-hosted Laya model remains the rollback baseline
throughout.

------------------------------------------------------------------------

## 10. Inference integration

### 10.1 Runtime abstraction

The Gmail application should not hard-code the assumption that all Laya
versions run through Ollama.

Define a provider interface:

``` python
from typing import Protocol, Any

class LayaDecisionProvider(Protocol):
    def predict(self, state: str, questions: dict[str, Any]) -> dict[str, Any]:
        ...
```

Implement separate providers:

``` text
OllamaLayaProvider
NativeLayaProvider
```

The provider is selected through configuration:

``` env
LAYA_PROVIDER=ollama
LAYA_OLLAMA_URL=http://localhost:11434/v1/systemone

# Candidate local runtime, when validated
LAYA_NATIVE_URL=http://127.0.0.1:8001/v1/systemone
```

The exact endpoint and request/response contract must be verified
against the installed Laya runtime. Do not assume the native server
exposes the same route until tested.

### 10.2 Shadow mode

In shadow mode:

-   The production decision comes from the existing Ollama provider.
-   The fine-tuned candidate receives the same sanitized input.
-   Candidate outputs are stored separately.
-   Candidate outputs do not trigger Gmail actions, calendar events, or
    notifications.
-   Differences are reviewed and evaluated.

### 10.3 Promotion and rollback

Promotion must be a configuration change after approval, not an
automatic overwrite of the existing model.

Retain:

-   Original Ollama model.
-   Original Hugging Face checkpoint.
-   Fine-tuned candidate checkpoint.
-   Training snapshot and manifest.
-   Evaluation report.
-   Conversion report, if applicable.

Rollback must restore the previous provider/model configuration without
retraining.

------------------------------------------------------------------------

## 11. Suggested project structure

``` text
laya-gmail-assistant/
  app/
    gmail/
    feedback/
    laya/
      provider.py
      ollama_provider.py
      native_provider.py
      routing.py

  training/
    inspect_model.py
    export_snapshot.py
    validate_dataset.py
    build_datasets.py
    train_laya.py
    evaluate_laya.py
    compare_models.py
    test_ollama_compatibility.py
    register_model.py
    promote_model.py

  data/
    training/
      snapshots/
      datasets/
      reports/

  models/
    laya-base/
    candidates/
    registry.json

  configs/
    training.yaml
    inference.yaml

  logs/
    training/
    evaluation/
```

------------------------------------------------------------------------

## 12. Configuration

Example `training.yaml`:

``` yaml
model:
  repository: convaiinnovations/laya
  revision: null
  local_path: ./models/laya-base

dataset:
  snapshot_path: ./data/training/snapshots/latest
  task: priority
  split_strategy: thread_grouped

training:
  device: cpu
  num_threads: 4
  max_concurrent_jobs: 1
  method: native
  output_dir: ./models/candidates/laya-priority-v1

evaluation:
  validation_required: true
  test_required: true
  compare_with_base: true
  save_predictions: true

deployment:
  default_provider: ollama
  shadow_mode: true
  automatic_promotion: false
```

This is an application-level configuration proposal. Map its values to
the actual training library options only after inspecting the installed
CLI/API.

------------------------------------------------------------------------

## 13. Testing requirements

### Unit tests

-   Snapshot exporter includes only eligible feedback.
-   Snapshot IDs are unique and immutable.
-   Duplicate detection works.
-   Thread-based split prevents leakage.
-   Label validation rejects unknown labels.
-   Preprocessing is deterministic.
-   Model registry records the correct checkpoint and snapshot.

### Integration tests

-   Original checkpoint loads.
-   Original Laya predictions are produced.
-   A small training run completes.
-   Fine-tuned checkpoint reloads.
-   Candidate predictions use the expected schema.
-   Evaluation report is generated.
-   Runtime provider can switch between Ollama and native Laya.
-   Shadow mode does not trigger external actions.
-   Rollback restores the baseline provider.

### Regression tests

Maintain a fixed set of representative emails:

-   Critical production incident.
-   Time-sensitive client request.
-   Meeting invitation.
-   Approval request.
-   Informational newsletter.
-   Routine report.
-   Ambiguous request.
-   Long thread with quoted history.
-   Duplicate notification.
-   Email with misleading urgency wording.

Store expected human-reviewed labels and review model changes against
this corpus.

------------------------------------------------------------------------

## 14. Security, privacy, and governance

-   Keep OAuth tokens and Gmail credentials out of training datasets.
-   Do not commit email bodies, snapshots, checkpoints, or model outputs
    to public Git repositories.
-   Encrypt or otherwise protect local training data according to
    enterprise policy.
-   Minimize retained email content.
-   Keep an audit trail for feedback corrections and model promotions.
-   Record model/data provenance and dependency versions.
-   Verify model and package licences before enterprise use.
-   Do not upload private Gmail data to Hugging Face or other hosted
    services unless explicitly approved.
-   Treat model-generated predictions as untrusted until validated.
-   Require human approval before changing production model behaviour.

------------------------------------------------------------------------

## 15. Implementation phases and deliverables

  -----------------------------------------------------------------------
  Phase                   Work                    Deliverable
  ----------------------- ----------------------- -----------------------
  0                       Inspect original Laya   Architecture inspection
                          model and licence       report

  1                       Acquire original        Reproducible baseline
                          checkpoint and load it  
                          locally                 

  2                       Export and validate     Immutable snapshot
                          feedback snapshot       

  3                       Prepare priority        Train/validation/test
                          dataset                 files

  4                       Run small CPU training  Candidate checkpoint
                          experiment              

  5                       Evaluate candidate      Metrics and comparison
                          against baseline        report

  6                       Test Ollama             Compatibility decision
                          compatibility           

  7                       Implement shadow        Shadow-mode integration
                          inference               

  8                       Review and promote or   Approved deployment or
                          reject                  rollback
  -----------------------------------------------------------------------

### Phase 0 exit criteria

Do not begin custom training until:

-   The original checkpoint is available locally.
-   The licence is reviewed.
-   The model class and decision heads are identified.
-   The native training API/CLI is verified.
-   A minimal baseline prediction succeeds.
-   The training data schema is confirmed.

### Phase 6 exit criteria

Do not claim Ollama support until:

-   The exact fine-tuned model loads in Ollama.
-   The full decision output is reproduced.
-   A fixed corpus produces acceptably equivalent outputs.
-   The model survives restart and reload.
-   Memory and latency are measured.

------------------------------------------------------------------------

## 16. Risks and mitigations

  -----------------------------------------------------------------------
  Risk                                Mitigation
  ----------------------------------- -----------------------------------
  Ollama model blob is not a          Download the original model
  trainable checkpoint                checkpoint

  Laya trainer does not support       Verify package support; use a
  Windows CPU                         compatible environment or
                                      source-based implementation

  Generic Hugging Face trainer omits  Inspect and preserve the complete
  decision heads                      Laya model class

  Wrong loss function changes         Use the official Laya objective
  decision semantics                  where possible

  CPU memory exhaustion               Small experiments, stop Ollama,
                                      monitor memory

  Dataset leakage                     Split by thread and deduplicate

  Poor critical-email recall          Evaluate critical class separately

  Calibration degradation             Measure calibration and retain
                                      baseline

  Ollama cannot load ModernBERT/Laya  Use a compatible local Laya runtime

  Fine-tuned artifact cannot reload   Add checkpoint reload tests before
                                      evaluation

  Unreviewed feedback contaminates    Train only on confirmed human
  labels                              corrections
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 17. Reference documentation

Verify the current versions and instructions before implementation:

-   Laya model: https://huggingface.co/convaiinnovations/laya
-   Hugging Face Hub download:
    https://huggingface.co/docs/huggingface_hub/guides/cli
-   Hugging Face Transformers: https://huggingface.co/docs/transformers
-   Hugging Face PEFT: https://huggingface.co/docs/peft
-   Ollama import models: https://docs.ollama.com/import
-   Ollama Modelfile: https://docs.ollama.com/modelfile

------------------------------------------------------------------------

## 18. Final recommendation

For this Windows CPU-only environment, implement the project in this
order:

1.  Obtain and inspect the original Laya checkpoint.
2.  Verify the official Laya training implementation and its exact
    dataset schema.
3.  Export a small, human-approved Gmail priority snapshot.
4.  Run a baseline and a small native CPU training experiment.
5.  Evaluate whether the fine-tuned checkpoint improves priority
    decisions and calibration.
6.  Test Ollama compatibility independently.
7.  If Ollama cannot execute the complete Laya architecture, serve the
    candidate using a compatible local Laya runtime while retaining
    Ollama as the baseline.

**Do not make Ollama compatibility a prerequisite for starting the
training experiment.** Keep training, evaluation, conversion, and
deployment as separate stages so that a runtime limitation does not
invalidate the feedback-learning pipeline.
