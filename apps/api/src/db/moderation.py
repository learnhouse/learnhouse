"""Reports of objectionable content or people, and per-user blocks.

``content_report`` is one report by one person about a discussion, a reply,
a message or a person in an org. It keeps a plain-text snapshot of what was
reported and who wrote it, so admins can review it even after the content is
edited or deleted. For messages the snapshot is all admins ever see.

``user_block`` is one person blocking another, across every org: the blocker
stops seeing the blocked person's posts, replies and group messages, and the
two can't direct-message each other.
"""

from typing import Optional

from sqlalchemy import JSON, BigInteger, Column, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


REPORT_TARGET_TYPES = ("discussion", "comment", "message", "user")
REPORT_REASONS = ("spam", "harassment", "hate", "sexual", "violence", "self_harm", "other")
REPORT_STATUSES = ("open", "resolved", "dismissed")


class ContentReport(SQLModel, table=True):
    __tablename__ = "content_report"
    __table_args__ = (
        Index("ix_content_report_report_uuid", "report_uuid", unique=True),
        Index("ix_content_report_org_status", "org_id", "status"),
        Index("ix_content_report_target", "target_type", "target_uuid"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    report_uuid: str = Field(sa_column=Column(String(100), nullable=False))
    org_id: int = Field(
        sa_column=Column(BigInteger, ForeignKey("organization.id", ondelete="CASCADE"), nullable=False)
    )
    reporter_user_id: int = Field(
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    )
    # One of REPORT_TARGET_TYPES; target_uuid is that object's uuid.
    target_type: str = Field(sa_column=Column(String(20), nullable=False))
    target_uuid: str = Field(sa_column=Column(String(100), nullable=False))
    # Who wrote the reported content (or the reported person).
    target_user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
    )
    # One of REPORT_REASONS.
    reason: str = Field(sa_column=Column(String(20), nullable=False))
    details: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    content_snapshot: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    # Where the content lives, for linking: community_uuid, discussion_uuid.
    context: Optional[dict] = Field(default=None, sa_column=Column(JSON, nullable=True))
    # One of REPORT_STATUSES.
    status: str = Field(
        default="open", sa_column=Column(String(20), nullable=False, server_default="open")
    )
    resolution_note: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    resolved_by_user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
    )
    # ISO 8601 UTC strings, like messaging and notifications.
    resolved_at: Optional[str] = Field(default=None, sa_column=Column(String, nullable=True))
    creation_date: str = Field(default="", sa_column=Column(String, nullable=False, server_default=""))


class UserBlock(SQLModel, table=True):
    __tablename__ = "user_block"
    __table_args__ = (
        UniqueConstraint("blocker_user_id", "blocked_user_id", name="uq_user_block_pair"),
        Index("ix_user_block_blocker_user_id", "blocker_user_id"),
        Index("ix_user_block_blocked_user_id", "blocked_user_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    blocker_user_id: int = Field(
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    )
    blocked_user_id: int = Field(
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    )
    creation_date: str = Field(default="", sa_column=Column(String, nullable=False, server_default=""))
