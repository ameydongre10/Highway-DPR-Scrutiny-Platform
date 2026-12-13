"""SQLAlchemy ORM models for DPR SENTINEL canonical evidence graph and audit ledger."""

from datetime import datetime, timezone
from decimal import Decimal
import uuid
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="VIEWER")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    replaced_by_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    nh_number: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(64), nullable=False)
    road_configuration: Mapped[str] = mapped_column(String(64), nullable=False, default="4-LANE_DIVIDED")
    terrain_type: Mapped[str] = mapped_column(String(32), nullable=False, default="PLAIN")
    design_speed_kmph: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    rule_pack_id: Mapped[str] = mapped_column(String(64), nullable=False, default="IRC:SP:84-2019")
    start_chainage_m: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    end_chainage_m: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_synthetic_benchmark: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    packages: Mapped[list["HighwayPackage"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    revisions: Mapped[list["Revision"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class HighwayPackage(Base):
    __tablename__ = "highway_packages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    package_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    consultant_name: Mapped[str] = mapped_column(String(255), nullable=False, default="Unassigned Consultant")
    length_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    project: Mapped["Project"] = relationship(back_populates="packages")


class Revision(Base):
    __tablename__ = "revisions"
    __table_args__ = (UniqueConstraint("project_id", "revision_label", name="uq_project_revision_label"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_label: Mapped[str] = mapped_column(String(32), nullable=False)  # R1, R2, R3
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    notes: Mapped[str] = mapped_column(Text, default="")
    gate1_status: Mapped[str] = mapped_column(String(32), default="PENDING")  # PENDING, BLOCKED, UNABLE_TO_VALIDATE, PASSED
    gate2_status: Mapped[str] = mapped_column(String(32), default="PENDING")  # PENDING, SIGNED_OFF, REJECTED
    gate2_signed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    gate2_signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gate2_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    project: Mapped["Project"] = relationship(back_populates="revisions")


class DocumentBlob(Base):
    __tablename__ = "document_blobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class BlobContent(Base):
    """Database copy of an uploaded file, used when the host's local disk is wiped on restart."""

    __tablename__ = "blob_contents"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    blob_id: Mapped[str] = mapped_column(ForeignKey("document_blobs.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # DPR, SCHEDULES, BOQ, ALIGNMENT, DRAWINGS, CAD
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)  # PENDING, PROCESSING, COMPLETED, PARTIAL, FAILED
    extraction_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality_flags: Mapped[dict] = mapped_column(JSON, default=dict)
    is_duplicate_of_doc_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    blob: Mapped["DocumentBlob"] = relationship()
    pages: Mapped[list["DocumentPage"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("document_id", "page_number", name="uq_doc_page_num"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width_pt: Mapped[float] = mapped_column(Float, default=0.0)
    height_pt: Mapped[float] = mapped_column(Float, default=0.0)
    estimated_dpi: Mapped[float | None] = mapped_column(Float, nullable=True)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    is_scanned_low_dpi: Mapped[bool] = mapped_column(Boolean, default=False)
    is_empty: Mapped[bool] = mapped_column(Boolean, default=False)
    has_raster_table: Mapped[bool] = mapped_column(Boolean, default=False)
    text_excerpt: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

    document: Mapped["Document"] = relationship(back_populates="pages")


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", nullable=False)  # QUEUED, RUNNING, COMPLETED, FAILED
    current_stage: Mapped[str] = mapped_column(String(64), default="QUEUED")
    stages_completed: Mapped[int] = mapped_column(Integer, default=0)
    total_stages: Mapped[int] = mapped_column(Integer, default=5)
    files_processed: Mapped[int] = mapped_column(Integer, default=0)
    total_files: Mapped[int] = mapped_column(Integer, default=0)
    pages_processed: Mapped[int] = mapped_column(Integer, default=0)
    total_pages: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint_data: Mapped[dict] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CanonicalEntity(Base):
    __tablename__ = "canonical_entities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    source_page: Mapped[int] = mapped_column(Integer, default=1)
    source_bbox: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_role: Mapped[str] = mapped_column(String(32), nullable=False)  # DPR, SCHEDULE_B, ALIGNMENT, DRAWING
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # BRIDGE, CULVERT, VUP, PUP, TCS, CURVE, PVI, STATION
    canonical_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    raw_identifier: Mapped[str] = mapped_column(String(128), nullable=False)
    track: Mapped[str] = mapped_column(String(32), default="MCW", nullable=False, index=True)
    chainage_m: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    end_chainage_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)


class ChainageSegment(Base):
    __tablename__ = "chainage_segments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    source_page: Mapped[int] = mapped_column(Integer, default=1)
    source_bbox: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)  # SCHEDULE_B, DPR, ALIGNMENT
    track: Mapped[str] = mapped_column(String(32), nullable=False, default="MCW")
    start_chainage_m: Mapped[float] = mapped_column(Float, nullable=False)
    end_chainage_m: Mapped[float] = mapped_column(Float, nullable=False)
    stated_length_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    tcs_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    geometry_coords: Mapped[list | None] = mapped_column(JSON, nullable=True)


class EntityLink(Base):
    __tablename__ = "entity_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    left_entity_id: Mapped[str] = mapped_column(ForeignKey("canonical_entities.id", ondelete="CASCADE"), nullable=False)
    right_entity_id: Mapped[str] = mapped_column(ForeignKey("canonical_entities.id", ondelete="CASCADE"), nullable=False)
    link_status: Mapped[str] = mapped_column(String(32), nullable=False)  # MATCHED, DRIFT, CONFLICT
    chainage_delta_m: Mapped[float] = mapped_column(Float, default=0.0)


class ScheduleDeviation(Base):
    __tablename__ = "schedule_deviations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    source_page: Mapped[int] = mapped_column(Integer, default=1)
    track: Mapped[str] = mapped_column(String(32), default="MCW")
    start_chainage_m: Mapped[float] = mapped_column(Float, nullable=False)
    end_chainage_m: Mapped[float] = mapped_column(Float, nullable=False)
    parameter: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), default="")
    approval_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")


class BOQItem(Base):
    __tablename__ = "boq_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    source_document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    source_page: Mapped[int] = mapped_column(Integer, default=1)
    source_row: Mapped[int] = mapped_column(Integer, default=1)
    source_sheet: Mapped[str] = mapped_column(String(128), default="")
    source_bbox: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    item_no: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="GENERAL", index=True)
    unit: Mapped[str] = mapped_column(String(32), default="")
    is_lump_sum: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stated_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    stated_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("0"))
    stated_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    verified_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    arithmetic_variance: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    sor_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sor_reference_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    formula_error: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duplicate_cluster_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mad_z_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_statistical_outlier: Mapped[bool] = mapped_column(Boolean, default=False)


class RuleVersion(Base):
    __tablename__ = "rule_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pack_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rules_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    finding_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # CRITICAL, MAJOR, MINOR, ADVISORY, INFORMATIONAL
    proof_class: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # CONFIRMED, POTENTIAL, UNABLE_TO_VALIDATE
    gate_1_blocker: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    clause_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verification_method: Mapped[str] = mapped_column(String(128), nullable=False)
    extracted_value: Mapped[str] = mapped_column(Text, default="")
    expected_value: Mapped[str] = mapped_column(Text, default="")
    track: Mapped[str | None] = mapped_column(String(32), nullable=True)
    chainage_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    financial_impact_inr: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"))
    ai_assisted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ai_tainted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    schedule_d_suppressed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)  # OPEN, APPROVED, REJECTED, RESOLVED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    evidences: Mapped[list["FindingEvidence"]] = relationship(back_populates="finding", cascade="all, delete-orphan")
    decisions: Mapped[list["ReviewerDecision"]] = relationship(back_populates="finding", cascade="all, delete-orphan")


class FindingEvidence(Base):
    __tablename__ = "finding_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, default=1)
    bbox: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # Normalized {x0, y0, x1, y1} or null if unavailable
    comparison_role: Mapped[str] = mapped_column(String(32), default="PRIMARY")  # PRIMARY, COMPARISON
    extracted_snippet: Mapped[str] = mapped_column(Text, default="")
    coordinates_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    finding: Mapped["Finding"] = relationship(back_populates="evidences")
    document: Mapped["Document"] = relationship()


class ReviewerDecision(Base):
    __tablename__ = "reviewer_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    user_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)  # APPROVED, REJECTED, COMMENT
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    finding: Mapped["Finding"] = relationship(back_populates="decisions")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    sequence_no: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    user_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    finding_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    justification: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


Index("ix_findings_rev_sev_proof", Finding.revision_id, Finding.severity, Finding.proof_class)
