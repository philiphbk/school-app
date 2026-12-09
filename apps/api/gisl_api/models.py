"""Database tables for the results-first product.

Every school-owned row carries school_id. Access checks in the API always
filter by the school of the signed-in membership.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _fk(target: str, *, nullable: bool = False, ondelete: str = "RESTRICT") -> Mapped:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True
    )


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# Identity and access -------------------------------------------------------

ROLES = ("admin", "coordinator", "approver", "teacher", "bursar", "guardian")


class School(Base):
    __tablename__ = "schools"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = _created()
    # Shown on report cards, receipts and emails.
    tagline: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(300))
    phone: Mapped[str | None] = mapped_column(String(100))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    motto: Mapped[str | None] = mapped_column(String(300))
    logo_png: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    # Set whenever logo_png is set or cleared; also tells whether a logo exists.
    logo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = _created()
    __table_args__ = (Index("uq_users_email_lower", func.lower(email), unique=True),)


class SchoolMembership(Base):
    __tablename__ = "school_memberships"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = _created()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"role IN {ROLES!r}", name="role_known"),
        Index(
            "uq_active_membership",
            "school_id",
            "user_id",
            "role",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id", ondelete="CASCADE")
    school_id: Mapped[uuid.UUID] = _fk("schools.id", ondelete="CASCADE")
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(320), index=True)
    succeeded: Mapped[bool] = mapped_column(Boolean)
    attempted_at: Mapped[datetime] = _created()


class Invitation(Base):
    """Single-use invitation. Guardian invitations name the pupil to link."""

    __tablename__ = "invitations"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    email: Mapped[str] = mapped_column(String(320))
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    pupil_id: Mapped[uuid.UUID | None] = _fk("pupils.id", nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(f"role IN {ROLES!r}", name="role_known"),
        CheckConstraint("role <> 'guardian' OR pupil_id IS NOT NULL", name="guardian_has_pupil"),
    )


class GuardianPupilLink(Base):
    __tablename__ = "guardian_pupil_links"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    relationship: Mapped[str | None] = mapped_column(String(60))
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _fk("users.id")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index(
            "uq_active_guardian_link",
            "user_id",
            "pupil_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


# Academic records ----------------------------------------------------------


class AcademicYear(Base):
    __tablename__ = "academic_years"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    name: Mapped[str] = mapped_column(String(40))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    __table_args__ = (
        UniqueConstraint("school_id", "name"),
        CheckConstraint("starts_on < ends_on", name="dates_ordered"),
    )


class Term(Base):
    __tablename__ = "terms"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    academic_year_id: Mapped[uuid.UUID] = _fk("academic_years.id")
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(40))
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    next_term_begins: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (
        UniqueConstraint("academic_year_id", "number"),
        CheckConstraint("starts_on IS NULL OR ends_on IS NULL OR starts_on <= ends_on", name="dates_ordered"),
        CheckConstraint("number BETWEEN 1 AND 3", name="number_range"),
        Index(
            "uq_one_current_term",
            "school_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )


class ClassGroup(Base):
    __tablename__ = "class_groups"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    name: Mapped[str] = mapped_column(String(80))
    level_order: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    __table_args__ = (UniqueConstraint("school_id", "name"),)


class Pupil(Base):
    __tablename__ = "pupils"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    admission_number: Mapped[str] = mapped_column(String(40))
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    other_names: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    created_at: Mapped[datetime] = _created()
    __table_args__ = (
        UniqueConstraint("school_id", "admission_number"),
        CheckConstraint(
            "status IN ('active', 'withdrawn', 'graduated')", name="status_known"
        ),
    )


class Enrollment(Base):
    """A pupil's class for one academic year. Past years are never rewritten."""

    __tablename__ = "enrollments"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    academic_year_id: Mapped[uuid.UUID] = _fk("academic_years.id")
    class_group_id: Mapped[uuid.UUID] = _fk("class_groups.id")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    __table_args__ = (
        UniqueConstraint("pupil_id", "academic_year_id"),
        CheckConstraint("status IN ('active', 'withdrawn')", name="status_known"),
    )


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    name: Mapped[str] = mapped_column(String(100))
    display_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    __table_args__ = (UniqueConstraint("school_id", "name"),)


class TeacherAssignment(Base):
    """A teacher is assigned a class for a term: all subjects or one subject."""

    __tablename__ = "teacher_assignments"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    class_group_id: Mapped[uuid.UUID] = _fk("class_groups.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    subject_id: Mapped[uuid.UUID | None] = _fk("subjects.id", nullable=True)
    is_class_teacher: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    __table_args__ = (
        UniqueConstraint(
            "term_id", "class_group_id", "user_id", "subject_id", postgresql_nulls_not_distinct=True
        ),
    )


# Marking and reports -------------------------------------------------------


class GradePolicyVersion(Base):
    """Immutable once used. A change creates the next version."""

    __tablename__ = "grade_policy_versions"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    version: Mapped[int] = mapped_column(Integer)
    components: Mapped[list] = mapped_column(JSONB)
    bands: Mapped[list] = mapped_column(JSONB)
    absent_counts_as_zero: Mapped[bool] = mapped_column(Boolean)
    pass_mark: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    created_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("school_id", "version"),)


MARKSHEET_STATUSES = ("draft", "submitted", "returned", "approved")


class Marksheet(Base):
    __tablename__ = "marksheets"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    class_group_id: Mapped[uuid.UUID] = _fk("class_groups.id")
    subject_id: Mapped[uuid.UUID] = _fk("subjects.id")
    policy_version_id: Mapped[uuid.UUID] = _fk("grade_policy_versions.id")
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = _created()
    updated_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    return_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("term_id", "class_group_id", "subject_id"),
        CheckConstraint(f"status IN {MARKSHEET_STATUSES!r}", name="status_known"),
    )


class Score(Base):
    """One pupil's marks on one marksheet.

    status entered: components holds every component as a decimal string.
    status absent or exempt: components is empty. No row means missing.
    """

    __tablename__ = "scores"
    id: Mapped[uuid.UUID] = _id()
    marksheet_id: Mapped[uuid.UUID] = _fk("marksheets.id", ondelete="CASCADE")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    status: Mapped[str] = mapped_column(String(20))
    components: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    __table_args__ = (
        UniqueConstraint("marksheet_id", "pupil_id"),
        CheckConstraint("status IN ('entered', 'absent', 'exempt')", name="status_known"),
    )


class ReportComment(Base):
    __tablename__ = "report_comments"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    class_teacher_comment: Mapped[str | None] = mapped_column(Text)
    head_comment: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("term_id", "pupil_id"),)


RELEASE_STATUSES = ("approved", "published", "superseded", "withdrawn")


class ReportRelease(Base):
    """An approved, immutable set of reports for one class and term."""

    __tablename__ = "report_releases"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    class_group_id: Mapped[uuid.UUID] = _fk("class_groups.id")
    revision: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    policy_version_id: Mapped[uuid.UUID] = _fk("grade_policy_versions.id")
    template_version: Mapped[str] = mapped_column(String(20))
    approved_by: Mapped[uuid.UUID] = _fk("users.id")
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    supersedes_id: Mapped[uuid.UUID | None] = _fk("report_releases.id", nullable=True)
    correction_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("term_id", "class_group_id", "revision"),
        CheckConstraint(f"status IN {RELEASE_STATUSES!r}", name="status_known"),
        Index(
            "uq_one_published_release",
            "term_id",
            "class_group_id",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
        Index(
            "uq_one_pending_release",
            "term_id",
            "class_group_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )


class PublishedPupilReport(Base):
    """The frozen report for one pupil in a release. Never updated."""

    __tablename__ = "pupil_reports"
    id: Mapped[uuid.UUID] = _id()
    release_id: Mapped[uuid.UUID] = _fk("report_releases.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("release_id", "pupil_id"),)


class ReportAcknowledgment(Base):
    __tablename__ = "report_acknowledgments"
    id: Mapped[uuid.UUID] = _id()
    pupil_report_id: Mapped[uuid.UUID] = _fk("pupil_reports.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    acknowledged_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("pupil_report_id", "user_id"),)


# Operations ----------------------------------------------------------------


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    actor_user_id: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = _created()


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    kind: Mapped[str] = mapped_column(String(20))
    file_name: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _created()


class PromotionRun(Base):
    """A reviewed promotion from one academic year to the next. Runs once."""

    __tablename__ = "promotion_runs"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    from_year_id: Mapped[uuid.UUID] = _fk("academic_years.id")
    to_year_id: Mapped[uuid.UUID] = _fk("academic_years.id")
    plan: Mapped[dict] = mapped_column(JSONB)
    executed_by: Mapped[uuid.UUID] = _fk("users.id")
    executed_at: Mapped[datetime] = _created()
    __table_args__ = (UniqueConstraint("school_id", "from_year_id"),)


OUTBOX_STATUSES = ("pending", "sent", "failed", "cancelled")


class OutboxMessage(Base):
    """An email queued in the same transaction as the change it reports.

    The body can hold a single-use link, so it is erased once the message is
    sent, fails for good or is cancelled. Only delivery metadata remains.
    """

    __tablename__ = "outbox_messages"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    kind: Mapped[str] = mapped_column(String(40))
    to_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(200))
    body_text: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    related_type: Mapped[str | None] = mapped_column(String(40))
    related_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_error: Mapped[str | None] = mapped_column(String(500))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    __table_args__ = (
        CheckConstraint(f"status IN {OUTBOX_STATUSES!r}", name="status_known"),
        Index("ix_outbox_due", "next_attempt_at", postgresql_where=text("status = 'pending'")),
    )


class PasswordReset(Base):
    """Single-use, short-lived password reset sent by email."""

    __tablename__ = "password_resets"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", ondelete="CASCADE")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Attendance ----------------------------------------------------------------

ATTENDANCE_STATUSES = ("present", "late", "absent", "excused")


class AttendanceRegister(Base):
    """One class's register for one school day. Taking it again corrects it."""

    __tablename__ = "attendance_registers"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    class_group_id: Mapped[uuid.UUID] = _fk("class_groups.id")
    day: Mapped[date] = mapped_column(Date)
    taken_by: Mapped[uuid.UUID] = _fk("users.id")
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("class_group_id", "day"),)


class AttendanceMark(Base):
    __tablename__ = "attendance_marks"
    id: Mapped[uuid.UUID] = _id()
    register_id: Mapped[uuid.UUID] = _fk("attendance_registers.id", ondelete="CASCADE")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    status: Mapped[str] = mapped_column(String(10))
    __table_args__ = (
        UniqueConstraint("register_id", "pupil_id"),
        CheckConstraint(f"status IN {ATTENDANCE_STATUSES!r}", name="status_known"),
    )


# Fees ----------------------------------------------------------------------
#
# Money is held as whole kobo. Invoices and payments are separate records;
# a payment is never edited or deleted. A reversal is a new negative
# payment linked to the one it cancels.


class SchoolCounter(Base):
    """Gap-free running numbers per school, such as invoice and receipt numbers."""

    __tablename__ = "school_counters"
    school_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("schools.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(String(30), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    term_id: Mapped[uuid.UUID] = _fk("terms.id")
    number: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(120))
    total_kobo: Mapped[int] = mapped_column(Integer)
    due_on: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID] = _fk("users.id")
    created_at: Mapped[datetime] = _created()
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    void_reason: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("school_id", "number"),
        Index("uq_invoice_title_per_term", "pupil_id", "term_id", "title", unique=True, postgresql_where=text("voided_at IS NULL")),
        CheckConstraint("total_kobo > 0", name="total_positive"),
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[uuid.UUID] = _id()
    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id", ondelete="CASCADE")
    position: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(200))
    amount_kobo: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("amount_kobo > 0", name="amount_positive"),)


PAYMENT_METHODS = ("cash", "transfer", "pos", "cheque", "paystack")


class Payment(Base):
    """Money received (positive) or a reversal of earlier money (negative)."""

    __tablename__ = "payments"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    pupil_id: Mapped[uuid.UUID] = _fk("pupils.id")
    receipt_number: Mapped[str] = mapped_column(String(30))
    amount_kobo: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    method: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str | None] = mapped_column(String(120))
    provider_reference: Mapped[str | None] = mapped_column(String(120))
    received_on: Mapped[date] = mapped_column(Date)
    recorded_by: Mapped[uuid.UUID | None] = _fk("users.id", nullable=True)
    recorded_at: Mapped[datetime] = _created()
    note: Mapped[str | None] = mapped_column(Text)
    reverses_id: Mapped[uuid.UUID | None] = _fk("payments.id", nullable=True)
    __table_args__ = (
        UniqueConstraint("school_id", "receipt_number"),
        # One payment per provider transaction, whichever path records it first.
        Index("uq_payment_provider_reference", "provider_reference", unique=True, postgresql_where=text("provider_reference IS NOT NULL")),
        # A payment can be reversed once.
        Index("uq_payment_reversal", "reverses_id", unique=True, postgresql_where=text("reverses_id IS NOT NULL")),
        CheckConstraint("amount_kobo <> 0", name="amount_nonzero"),
        CheckConstraint("(amount_kobo < 0) = (reverses_id IS NOT NULL)", name="negative_only_for_reversal"),
        CheckConstraint(f"method IN {PAYMENT_METHODS!r}", name="method_known"),
    )


class PaymentAllocation(Base):
    """How much of a payment settles which invoice. Reversals allocate negatively."""

    __tablename__ = "payment_allocations"
    id: Mapped[uuid.UUID] = _id()
    payment_id: Mapped[uuid.UUID] = _fk("payments.id")
    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    amount_kobo: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        UniqueConstraint("payment_id", "invoice_id"),
        CheckConstraint("amount_kobo <> 0", name="amount_nonzero"),
    )


ONLINE_STATUSES = ("initialized", "succeeded", "failed", "abandoned", "mismatch")


class OnlinePayment(Base):
    """A guardian's attempt to pay an invoice through Paystack."""

    __tablename__ = "online_payments"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID] = _fk("schools.id")
    invoice_id: Mapped[uuid.UUID] = _fk("invoices.id")
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    reference: Mapped[str] = mapped_column(String(120), unique=True)
    amount_kobo: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    status: Mapped[str] = mapped_column(String(20), default="initialized", server_default="initialized")
    authorization_url: Mapped[str | None] = mapped_column(String(500))
    payment_id: Mapped[uuid.UUID | None] = _fk("payments.id", nullable=True)
    detail: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = _created()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("amount_kobo > 0", name="amount_positive"),
        CheckConstraint(f"status IN {ONLINE_STATUSES!r}", name="status_known"),
    )


class ProviderEvent(Base):
    """Every webhook received, kept for reconciliation whatever its outcome."""

    __tablename__ = "provider_events"
    id: Mapped[uuid.UUID] = _id()
    school_id: Mapped[uuid.UUID | None] = _fk("schools.id", nullable=True)
    provider: Mapped[str] = mapped_column(String(20))
    event: Mapped[str] = mapped_column(String(60))
    reference: Mapped[str | None] = mapped_column(String(120), index=True)
    amount_kobo: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str | None] = mapped_column(String(3))
    signature_valid: Mapped[bool] = mapped_column(Boolean)
    outcome: Mapped[str] = mapped_column(String(30))
    detail: Mapped[str | None] = mapped_column(String(500))
    payload: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = _created()
