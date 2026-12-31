from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.session import Base


VALID_STATUSES: tuple[str, ...] = (
    "SUBMITTED",
    "VALIDATION_PENDING",
    "ASSIGNED",
    "IN_PROGRESS",
    "RESOLUTION_SUBMITTED",
    "RESOLVED",
    "ESCALATED",
    "DISPUTED",
    "REOPENED",
    "ON_HOLD",
    "REJECTED",
    "CLOSED",
)

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "SUBMITTED": {"VALIDATION_PENDING", "ASSIGNED", "RESOLUTION_SUBMITTED", "ESCALATED", "ON_HOLD", "REJECTED"},
    "VALIDATION_PENDING": {"ASSIGNED", "IN_PROGRESS", "RESOLUTION_SUBMITTED", "ESCALATED", "ON_HOLD", "REJECTED"},
    "ASSIGNED": {"IN_PROGRESS", "RESOLUTION_SUBMITTED", "ESCALATED", "ON_HOLD", "REJECTED"},
    "IN_PROGRESS": {"RESOLUTION_SUBMITTED", "RESOLVED", "ESCALATED", "ON_HOLD", "REJECTED"},
    "RESOLUTION_SUBMITTED": {"RESOLVED", "DISPUTED", "ESCALATED", "ON_HOLD", "REJECTED"},
    "RESOLVED": {"CLOSED", "DISPUTED"},
    "DISPUTED": {"REOPENED", "ON_HOLD", "REJECTED"},
    "REOPENED": {"ASSIGNED", "IN_PROGRESS", "ESCALATED", "RESOLUTION_SUBMITTED", "ON_HOLD", "REJECTED"},
    "ESCALATED": {"ASSIGNED", "IN_PROGRESS", "RESOLUTION_SUBMITTED", "RESOLVED", "ON_HOLD", "REJECTED"},
    "ON_HOLD": {"ASSIGNED", "IN_PROGRESS", "ESCALATED", "REOPENED", "REJECTED"},
    "REJECTED": {"REOPENED"},
    "CLOSED": {"REOPENED"},
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # citizen, officer, admin
    department_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Department(Base):
    """Exact schema mapped from data/raw/department_directory.csv."""

    __tablename__ = "departments"

    department_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    department_name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    service_scope: Mapped[str] = mapped_column(Text, nullable=False)
    jurisdiction_type: Mapped[str] = mapped_column(String(64), nullable=False)
    jurisdiction_mapping: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email_demo: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_channel: Mapped[str] = mapped_column(String(120), nullable=False)
    mock_webhook_id: Mapped[str] = mapped_column(String(120), nullable=False)
    is_real_contact: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)

    categories: Mapped[list["GrievanceCategory"]] = relationship(back_populates="department")


class GrievanceCategory(Base):
    """Exact schema mapped from data/raw/grievance_category_master.csv."""

    __tablename__ = "grievance_categories"

    category_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    subcategory: Mapped[str] = mapped_column(String(200), nullable=False)
    responsible_department_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=False, index=True
    )
    responsible_department: Mapped[str] = mapped_column(String(200), nullable=False)
    default_assignee: Mapped[str] = mapped_column(String(200), nullable=False)
    sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    identity_hiding: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    default_priority: Mapped[str] = mapped_column(String(20), nullable=False)
    auto_resolution_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    policy_note: Mapped[str] = mapped_column(Text, nullable=False)

    department: Mapped["Department"] = relationship(back_populates="categories")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("grievance_categories.category_id"), nullable=True
    )
    broad_location_taluka: Mapped[str | None] = mapped_column(String(120), nullable=True)
    broad_location_locality: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Grievance(Base):
    __tablename__ = "grievances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    citizen_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    citizen_email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    complaint_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    category_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("grievance_categories.category_id"), nullable=True, index=True
    )
    department_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=True, index=True
    )
    broad_location_taluka: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    broad_location_locality: Mapped[str | None] = mapped_column(String(120), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="SUBMITTED", nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(20), default="MEDIUM", nullable=False)
    priority_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    urgency: Mapped[str | None] = mapped_column(String(20), nullable=True)

    sensitive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    identity_hiding: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    ai_status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False, index=True)
    sentiment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    policy_decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    policy_rule: Mapped[str | None] = mapped_column(Text, nullable=True)

    incident_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("incidents.id"), nullable=True, index=True
    )
    sla_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sla_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    breach_risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    breach_risk_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Extension 01: Live policy versioning & dynamic schema fields
    policy_version: Mapped[str | None] = mapped_column(String(20), default="V1", nullable=True)
    extra_fields_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    missing_schema_fields_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)

    # Extension 05: Offline retry idempotency & silent-citizen reminders
    client_request_id: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_citizen_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Extension 07: 3-level escalation ladder (Duty Officer -> Supervisor -> Senior Officer -> Human Intervention)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_owner_role: Mapped[str] = mapped_column(String(40), default="DUTY_OFFICER", nullable=False)
    needs_human_intervention: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    escalation_deadline_history_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IncidentGrievance(Base):
    __tablename__ = "incident_grievances"
    __table_args__ = (UniqueConstraint("incident_id", "grievance_id", name="uq_incident_grievance"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(Integer, ForeignKey("incidents.id"), nullable=False, index=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class StatusHistory(Base):
    __tablename__ = "status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    department_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=False
    )
    assignee_name: Mapped[str] = mapped_column(String(200), nullable=False)
    assigned_by: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    policy_version_applied: Mapped[str | None] = mapped_column(String(20), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Stores mandatory AI_SYSTEM audit fields: actor, model, confidence, timestamp, reasoning."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("grievances.id"), nullable=True, index=True
    )
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # "AI_SYSTEM" or user_id
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("grievances.id"), nullable=True, index=True
    )
    recipient: Mapped[str] = mapped_column(String(200), nullable=False)
    channel: Mapped[str] = mapped_column(String(40), nullable=False)  # mock_email, mock_whatsapp, mock_webhook
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="SENT_MOCK", nullable=False)
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Escalation(Base):
    __tablename__ = "escalations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    escalated_by: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    trigger_key: Mapped[str | None] = mapped_column(String(160), unique=True, nullable=True)
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    owner_role: Mapped[str] = mapped_column(String(40), default="SUPERVISOR", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Dispute(Base):
    __tablename__ = "disputes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    citizen_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Attachment(Base):
    """Stores file path references only (never binary blobs in DB)."""

    __tablename__ = "attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PolicyVersion(Base):
    """Extension 01: Tracks live policy & schema update versions (V1 -> V2 -> V3 -> V4) without restarts."""

    __tablename__ = "policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    sequence_num: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)  # ACTIVE, SUPERSEDED, REJECTED
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    applied_by: Mapped[str] = mapped_column(String(64), default="AI_SYSTEM", nullable=False)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CategorySchemaField(Base):
    """Extension 01: Dynamic required/optional form fields added live per category (and optional taluka)."""

    __tablename__ = "category_schema_fields"
    __table_args__ = (
        UniqueConstraint("category_id", "taluka_scope", "field_key", name="uq_cat_taluka_field"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("grievance_categories.category_id"), nullable=False, index=True
    )
    taluka_scope: Mapped[str] = mapped_column(String(120), default="ALL", nullable=False)
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_question: Mapped[str] = mapped_column(Text, nullable=False)
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_added: Mapped[str] = mapped_column(String(20), default="V1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PolicyRuleOverride(Base):
    """Extension 01: Live taluka-scoped policy overrides (e.g., Nanded C001 -> Road Inspection, 4 days)."""

    __tablename__ = "policy_rule_overrides"
    __table_args__ = (
        UniqueConstraint("category_id", "taluka_scope", name="uq_policy_override_cat_taluka"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("grievance_categories.category_id"), nullable=False, index=True
    )
    taluka_scope: Mapped[str] = mapped_column(String(120), default="ALL", nullable=False)
    department_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=False
    )
    assignee_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    version_applied: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class SavedDraft(Base):
    """Extension 05: Persists unfinished citizen complaints so they can resume later."""

    __tablename__ = "saved_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    citizen_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    messages_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    draft_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    urgency: Mapped[str] = mapped_column(String(20), default="MEDIUM", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="OPEN", nullable=False)  # OPEN, SUBMITTED, DISCARDED
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class GrievanceTask(Base):
    """Extension 03: Linked multi-department sub-tasks with dependencies & hand-off loop detection."""

    __tablename__ = "grievance_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    department_id: Mapped[str | None] = mapped_column(
        String(20), ForeignKey("departments.department_id"), nullable=True
    )
    owner_name: Mapped[str] = mapped_column(String(200), nullable=False)
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="READY", nullable=False)  # READY, BLOCKED, IN_PROGRESS, COMPLETED, LOOP_ESCALATED
    depends_on_task_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("grievance_tasks.id"), nullable=True
    )
    required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    transfer_history_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    loop_stopped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    escalated_owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FieldVerification(Base):
    """Extension 04: Before/after photo verification & anti-spoofing assessment (never auto-proves repair)."""

    __tablename__ = "field_verifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    before_path: Mapped[str] = mapped_column(String(500), nullable=False)
    after_path: Mapped[str] = mapped_column(String(500), nullable=False)
    before_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    after_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    before_dhash: Mapped[str] = mapped_column(String(32), nullable=False)
    after_dhash: Mapped[str] = mapped_column(String(32), nullable=False)
    before_gps_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    after_gps_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    before_taken_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_taken_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verdict: Mapped[str] = mapped_column(String(40), nullable=False)  # PLAUSIBLE_FOR_REVIEW, NEEDS_MORE_EVIDENCE, SUSPICIOUS_HUMAN_REVIEW
    matched_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    suspicious_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    uncertain_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class FieldWorker(Base):
    """Field worker belonging to a department with Uber-style live availability."""

    __tablename__ = "field_workers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    department_id: Mapped[str] = mapped_column(String(16), ForeignKey("departments.department_id"), nullable=False, index=True)
    mobile: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)  # synthetic placeholder
    status: Mapped[str] = mapped_column(String(16), default="AVAILABLE", nullable=False)  # AVAILABLE, BUSY, OFFLINE
    completed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WorkerDispatch(Base):
    """Timed Uber-style worker offer / accept / timeout / auto-reassign history."""

    __tablename__ = "worker_dispatches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    grievance_id: Mapped[int] = mapped_column(Integer, ForeignKey("grievances.id"), nullable=False, index=True)
    incident_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("incidents.id"), nullable=True, index=True)
    worker_id: Mapped[int] = mapped_column(Integer, ForeignKey("field_workers.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # OFFERED, ACCEPTED, TIMED_OUT, DECLINED, COMPLETED
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    offer_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    work_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
