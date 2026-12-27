"""Answers to an organization's signup fields, one row per (org, person).

An answer belongs to the organization that asked: two organizations using the
same field key each keep their own. The row can exist before the membership (an
invited signup answers first and joins when the invitation is accepted) and
outlives it, so a person who comes back finds their answers. Read and written
through ``src/services/orgs/signup_answers.py`` only, which shows an
organization the answers of its current members.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OrgSignupAnswers(SQLModel, table=True):
    __tablename__ = "org_signup_answers"
    __table_args__ = (Index("ix_org_signup_answers_user", "user_id"),)

    org_id: int = Field(
        sa_column=Column(Integer, ForeignKey("organization.id", ondelete="CASCADE"), primary_key=True)
    )
    user_id: int = Field(
        sa_column=Column(Integer, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    )
    # Keyed by signup field key.
    answers: dict = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False, default=dict, server_default="{}")
    )
    updated_at: datetime = Field(
        default_factory=_now, sa_column=Column(DateTime(timezone=True), nullable=False, default=_now)
    )
