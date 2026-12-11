"""AWS Marketplace subscriptions (SaaS only).

A buyer who subscribes to LearnHouse on AWS Marketplace is sent to our
fulfillment URL with a registration token. Resolving that token tells us who
the buyer is (their AWS account and the license of their agreement); the buyer
then signs in and picks the organization the purchase is for. From then on the
organization's plan follows the license's entitlement instead of Stripe.

One row per AWS license. ``registration_id`` is the random handle the browser
carries between the landing POST and the setup page, so the AWS token never
reaches the client.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, text
from sqlmodel import Field, SQLModel


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AwsMarketplaceStatus:
    # Resolved, not yet attached to an organization.
    PENDING = "pending"
    # Attached and entitled: the organization's plan follows this license.
    ACTIVE = "active"
    # The agreement ended (cancelled, expired, not renewed).
    ENDED = "ended"


class AwsMarketplaceSubscription(SQLModel, table=True):
    __tablename__ = "aws_marketplace_subscription"
    __table_args__ = (
        Index("ix_aws_marketplace_subscription_org_id", "org_id"),
        Index("ix_aws_marketplace_subscription_account", "customer_aws_account_id"),
        # One active AWS subscription per organization, enforced by the
        # database so two links racing for the same org can't both win.
        Index(
            "uq_aws_marketplace_subscription_active_org",
            "org_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    registration_id: str = Field(sa_column=Column(String(64), nullable=False, unique=True))
    registration_expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    product_code: str = Field(sa_column=Column(String(64), nullable=False))
    customer_aws_account_id: str = Field(sa_column=Column(String(32), nullable=False))
    # Returned by ResolveCustomer for every subscription since 2026; kept
    # nullable for a buyer resolved without one.
    license_arn: Optional[str] = Field(
        default=None, sa_column=Column(String(255), nullable=True, unique=True)
    )
    # Deprecated identifier, recorded only for support lookups.
    customer_identifier: Optional[str] = Field(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    # SET NULL, not CASCADE: the AWS agreement outlives a deleted organization
    # and support needs the record to sort out the buyer.
    org_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            BigInteger, ForeignKey("organization.id", ondelete="SET NULL"), nullable=True
        ),
    )
    status: str = Field(
        default=AwsMarketplaceStatus.PENDING,
        sa_column=Column(String(16), nullable=False, default=AwsMarketplaceStatus.PENDING),
    )
    dimension: Optional[str] = Field(default=None, sa_column=Column(String(64), nullable=True))
    plan: Optional[str] = Field(default=None, sa_column=Column(String(32), nullable=True))
    expires_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    # No foreign key: deleting the user's account must not touch billing.
    linked_by_user_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    created_at: datetime = Field(
        default_factory=_now, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=_now, sa_column=Column(DateTime(timezone=True), nullable=False)
    )
