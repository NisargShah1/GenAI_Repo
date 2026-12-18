from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import Boolean, String, Text, DateTime, Integer, Float, ForeignKey, UniqueConstraint, Index, func, JSON
class Base(DeclarativeBase): pass
class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (
        Index("ix_email_messages_received_at", "received_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    gmail_message_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    gmail_thread_id: Mapped[str] = mapped_column(String(255), index=True)
    sender: Mapped[str|None] = mapped_column(String(500))
    subject: Mapped[str|None] = mapped_column(Text)
    body: Mapped[str|None] = mapped_column(Text)
    received_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    history_id: Mapped[str|None] = mapped_column(String(64))
    processed_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
class EmailPrediction(Base):
    __tablename__ = "email_predictions"
    __table_args__ = (
        Index("ix_email_predictions_category", "category"),
        Index("ix_email_predictions_priority", "priority"),
        Index("ix_email_predictions_decision", "decision"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("email_messages.gmail_message_id"))
    model: Mapped[str|None] = mapped_column(String(100))
    category: Mapped[str|None] = mapped_column(String(100))
    intent: Mapped[str|None] = mapped_column(String(100))
    priority: Mapped[int|None] = mapped_column(Integer)
    action: Mapped[str|None] = mapped_column(String(100))
    confidence: Mapped[float|None] = mapped_column(Float)
    decision: Mapped[str|None] = mapped_column(String(100))
    raw_result: Mapped[dict|None] = mapped_column(JSON)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
class EmailReminder(Base):
    __tablename__ = "email_reminders"
    __table_args__ = (UniqueConstraint("message_id", "action_type", name="uq_reminder_message_action"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("email_messages.gmail_message_id"))
    action_type: Mapped[str] = mapped_column(String(100))
    deadline_type: Mapped[str] = mapped_column(String(40))
    due_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str|None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
class EmailFeedback(Base):
    __tablename__ = "email_feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(ForeignKey("email_messages.gmail_message_id"))
    prediction_id: Mapped[int|None] = mapped_column(ForeignKey("email_predictions.id"))
    predicted_category: Mapped[str|None] = mapped_column(String(100))
    corrected_category: Mapped[str|None] = mapped_column(String(100))
    predicted_priority: Mapped[int|None] = mapped_column(Integer)
    corrected_priority: Mapped[int|None] = mapped_column(Integer)
    predicted_action: Mapped[str|None] = mapped_column(String(100))
    corrected_action: Mapped[str|None] = mapped_column(String(100))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
class SyncState(Base):
    __tablename__ = "sync_state"
    id: Mapped[int] = mapped_column(primary_key=True)
    history_id: Mapped[str|None] = mapped_column(String(64))
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())

class EmailLabel(Base):
    __tablename__ = "email_labels"
    __table_args__ = (
        UniqueConstraint("email_id", "label_name", name="uq_email_label_name"),
        Index("ix_email_labels_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    email_id: Mapped[int] = mapped_column(ForeignKey("email_messages.id"), index=True)
    label_name: Mapped[str] = mapped_column(String(120))
    gmail_label_id: Mapped[str|None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(40), default="PENDING")
    applied_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str|None] = mapped_column(String(80))
    error_message: Mapped[str|None] = mapped_column(String(500))


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    __table_args__ = (
        UniqueConstraint("email_id", "idempotency_key", name="uq_calendar_email_idem"),
        Index("ix_calendar_events_status", "event_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    email_id: Mapped[int] = mapped_column(ForeignKey("email_messages.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(120))
    google_event_id: Mapped[str|None] = mapped_column(String(255))
    event_title: Mapped[str|None] = mapped_column(String(300))
    event_start: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    event_end: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    event_status: Mapped[str] = mapped_column(String(40), default="PENDING")
    event_url: Mapped[str|None] = mapped_column(String(500))
    deadline_source: Mapped[str|None] = mapped_column(String(40))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    last_attempt_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str|None] = mapped_column(String(80))
    error_message: Mapped[str|None] = mapped_column(String(500))


class ProcessingHistory(Base):
    __tablename__ = "processing_history"
    __table_args__ = (
        Index("ix_processing_history_email_op", "email_id", "operation_type"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    email_id: Mapped[int] = mapped_column(ForeignKey("email_messages.id"), index=True)
    operation_type: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(40))
    attempt_number: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    trigger_source: Mapped[str] = mapped_column(String(30), default="AUTOMATIC")
    model_name: Mapped[str|None] = mapped_column(String(100))
    summary: Mapped[str|None] = mapped_column(String(500))
    error_code: Mapped[str|None] = mapped_column(String(80))
    error_message: Mapped[str|None] = mapped_column(String(500))


class FeedbackRecord(Base):
    __tablename__ = "feedback"
    __table_args__ = (Index("ix_feedback_review_status", "review_status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email_id: Mapped[int] = mapped_column(ForeignKey("email_messages.id"), index=True)
    prediction_id: Mapped[int|None] = mapped_column(ForeignKey("email_predictions.id"))
    source: Mapped[str] = mapped_column(String(40), default="CORRECTED")
    review_status: Mapped[str] = mapped_column(String(40), default="DRAFT")
    corrected_json: Mapped[dict|None] = mapped_column(JSON)
    changed_fields_json: Mapped[list|None] = mapped_column(JSON)
    reason: Mapped[str|None] = mapped_column(String(500))
    eligible_for_training: Mapped[bool] = mapped_column(Boolean, default=False)
    exclusion_reason: Mapped[str|None] = mapped_column(String(500))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class FeedbackRevision(Base):
    __tablename__ = "feedback_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), index=True)
    revision_number: Mapped[int] = mapped_column(Integer)
    previous_json: Mapped[dict|None] = mapped_column(JSON)
    new_json: Mapped[dict|None] = mapped_column(JSON)
    change_reason: Mapped[str|None] = mapped_column(String(500))
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DatasetSnapshot(Base):
    __tablename__ = "dataset_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    schema_version: Mapped[str] = mapped_column(String(20), default="1.0")
    filter_json: Mapped[dict|None] = mapped_column(JSON)
    manifest_json: Mapped[dict|None] = mapped_column(JSON)
    content_hash: Mapped[str] = mapped_column(String(128))
    artifact_directory: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(40), default="CREATED")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DatasetSnapshotItem(Base):
    __tablename__ = "dataset_snapshot_items"
    __table_args__ = (UniqueConstraint("snapshot_id", "feedback_id", name="uq_snapshot_feedback"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("dataset_snapshots.id"), index=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), index=True)
    partition: Mapped[str] = mapped_column(String(20))
    item_hash: Mapped[str] = mapped_column(String(128))


class TrainingJob(Base):
    __tablename__ = "training_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("dataset_snapshots.id"), index=True)
    strategy: Mapped[str] = mapped_column(String(60))
    base_model: Mapped[str] = mapped_column(String(120))
    config_json: Mapped[dict|None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(40), default="QUEUED")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    started_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    log_path: Mapped[str|None] = mapped_column(String(500))
    error_summary: Mapped[str|None] = mapped_column(String(500))
    candidate_model_version_id: Mapped[int|None] = mapped_column(Integer)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    strategy: Mapped[str] = mapped_column(String(60))
    base_model: Mapped[str] = mapped_column(String(120))
    artifact_path: Mapped[str] = mapped_column(String(500))
    artifact_hash: Mapped[str] = mapped_column(String(128))
    training_job_id: Mapped[int|None] = mapped_column(ForeignKey("training_jobs.id"))
    snapshot_id: Mapped[int|None] = mapped_column(ForeignKey("dataset_snapshots.id"))
    evaluation_json: Mapped[dict|None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(40), default="CANDIDATE")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    approved_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    deployed_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))


class ModelDeployment(Base):
    __tablename__ = "model_deployments"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    previous_model_version_id: Mapped[int|None] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40))
    initiated_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[object|None] = mapped_column(DateTime(timezone=True))
    result_summary: Mapped[str|None] = mapped_column(String(500))


class ModelEvaluation(Base):
    __tablename__ = "model_evaluations"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    snapshot_id: Mapped[int|None] = mapped_column(ForeignKey("dataset_snapshots.id"))
    metrics_json: Mapped[dict|None] = mapped_column(JSON)
    comparison_json: Mapped[dict|None] = mapped_column(JSON)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now())
