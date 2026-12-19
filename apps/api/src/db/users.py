import json
from typing import Literal, Optional, TYPE_CHECKING
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, computed_field, field_validator, model_validator
from pydantic.alias_generators import to_camel
from sqlmodel import Field, SQLModel
from sqlalchemy import JSON, Boolean, Column, Index
from sqlalchemy.dialects.postgresql import JSONB
from src.db.roles import RoleRead

if TYPE_CHECKING:
    from src.db.organizations import OrganizationRead



class UserBase(SQLModel):
    username: str
    first_name: str
    last_name: str
    email: EmailStr
    avatar_image: Optional[str] = ""
    bio: Optional[str] = ""
    details: Optional[dict] = Field(default_factory=dict, sa_column=Column(JSON))
    profile: Optional[dict] = Field(default_factory=dict, sa_column=Column(JSON))
    extra_metadata: Optional[dict] = Field(default=None, sa_column=Column(JSONB))

# Free-form profile fields are stored as-is and returned on every profile and
# member read, so each one is capped by its serialized size.
MAX_PROFILE_FIELD_BYTES = 64 * 1024


def _check_profile_field_size(value):
    if value is None:
        return value
    raw = value if isinstance(value, str) else json.dumps(value, default=str)
    if len(raw.encode("utf-8")) > MAX_PROFILE_FIELD_BYTES:
        raise ValueError(f"must be at most {MAX_PROFILE_FIELD_BYTES // 1024} KB")
    return value


class UserCreate(UserBase):
    first_name: str = ""
    last_name: str = ""
    password: str
    # Answers to the org's admin-defined signup fields, keyed by field key.
    #
    # SECURITY: this is the ONLY channel by which a public signup may influence
    # ``extra_metadata``. The inherited ``extra_metadata`` field is stripped on
    # the signup paths (see services/users/users.py); otherwise an anonymous
    # request could write an arbitrary blob. Values here are validated against
    # the org's declared fields before anything is stored.
    custom_fields: Optional[dict] = None

    _cap_profile_fields = field_validator("bio", "details", "profile")(
        _check_profile_field_size
    )


class UserUpdate(UserBase):
    username: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    # SECURITY: must be EmailStr (not str) so the user-profile update path
    # validates the format. UserBase already types email as EmailStr; this
    # redeclaration is kept only to signal it is a required field on update.
    email: EmailStr
    avatar_image: Optional[str] = ""
    bio: Optional[str] = ""
    details: Optional[dict] = Field(default_factory=dict)
    profile: Optional[dict] = Field(default_factory=dict)
    extra_metadata: Optional[dict] = None
    # Re-authentication for an email change (never stored): the current
    # password, or a two-factor code for accounts that have no password.
    current_password: Optional[str] = None
    mfa_code: Optional[str] = None

    _cap_profile_fields = field_validator("bio", "details", "profile")(
        _check_profile_field_size
    )


class UserUpdatePassword(SQLModel):
    old_password: str
    new_password: str


class UserRead(UserBase):
    # SECURITY/ROBUSTNESS: a response model must not re-validate what is already
    # stored. EmailStr (email-validator) rejects special-use names such as
    # ".local", so one anonymized account ("deleted-user-<id>@anonymized.local",
    # written by the GDPR scrub) turned every endpoint that returns its org's
    # members into a 500: the members list, the CSV export, course learners.
    # Addresses are validated where they enter the system (UserCreate,
    # UserUpdate, the auth and admin request bodies), not on the way out.
    email: str
    id: int
    user_uuid: str
    email_verified: bool = False
    last_login_at: Optional[str] = None
    signup_method: Optional[str] = None
    is_backoffice_staff: bool = False
    # The signed-in user's own interface choices (theme…), see UserPreferences.
    ui_preferences: Optional[dict] = None

    @model_validator(mode="before")
    @classmethod
    def _legacy_staff_flag(cls, data):
        # Session data cached before the Backoffice rename carries only
        # ``is_superadmin``; read it so a stale cache entry can't lock staff out.
        if isinstance(data, dict) and "is_backoffice_staff" not in data and "is_superadmin" in data:
            data = {**data, "is_backoffice_staff": bool(data["is_superadmin"])}
        return data

    # Deprecated: the pre-Backoffice name of ``is_backoffice_staff``. Shipped
    # mobile and desktop builds still read it; drop it once they no longer do.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_superadmin(self) -> bool:
        return self.is_backoffice_staff


UiTheme = Literal["light", "dark"]
A11yTextScale = Literal[100, 112, 125, 150]
A11yFont = Literal["default", "legible", "reading"]


class AccessibilityPreferences(BaseModel):
    """Accessible mode: the reader's display and input adjustments.

    Mirrors the web app's ``lib/a11y/preferences.ts``; the wire and stored
    format is camelCase like the rest of that blob (``textScale``). Every field
    has the standard-look default, so a client that sends only some fields
    still stores a complete setup, and unknown keys are dropped. ``enabled``
    is the mode itself: while it is false nothing applies, but the other
    fields are kept so turning the mode back on restores the reader's setup.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    enabled: bool = False
    text_scale: A11yTextScale = 100
    high_contrast: bool = False
    reduce_motion: bool = False
    strong_focus: bool = False
    font: A11yFont = "default"
    text_spacing: bool = False
    underline_links: bool = False
    large_targets: bool = False
    large_cursor: bool = False
    reading_guide: bool = False
    disable_single_key_shortcuts: bool = False
    captions: bool = False
    stop_autoplay: bool = False


class UserPreferences(BaseModel):
    """Interface preferences that follow the user across browsers and devices.

    Only what the client may set is modelled; unknown keys in the stored blob
    are ignored on read. ``theme`` is None until the user picks one (the web
    app then keeps the per-browser choice, light by default);
    ``accessibility`` is None until the user changes an accessible mode
    setting.
    """

    theme: Optional[UiTheme] = None
    accessibility: Optional[AccessibilityPreferences] = None


class UserPreferencesUpdate(BaseModel):
    """A partial update: only the fields sent are changed. ``accessibility``
    is replaced as a whole (clients send their full setup)."""

    theme: Optional[UiTheme] = None
    accessibility: Optional[AccessibilityPreferences] = None


class UserReadPublic(SQLModel):
    """User model for public-facing endpoints; excludes sensitive fields.

    SECURITY: This is the view returned to *any* authenticated user when they
    look up *another* user (by id/uuid/username, or via usergroup member lists).
    It must therefore NOT inherit from ``UserBase``, because ``UserBase`` (and
    ``UserRead``) expose PII / internal fields (``email``, ``signup_method``,
    ``is_backoffice_staff``, ``extra_metadata``) that would leak to anyone who can
    enumerate user ids. ``details`` and ``profile`` ARE included: they are the
    user's own public profile content (bio extension, links, etc.) that the
    public profile page renders, so they are intentionally exposed.
    """
    id: int
    user_uuid: str
    username: str
    first_name: str
    last_name: str
    email_verified: bool = False
    avatar_image: Optional[str] = ""
    bio: Optional[str] = ""
    details: Optional[dict] = None
    profile: Optional[dict] = None


class UserReadAuthor(SQLModel):
    """Minimal author projection for community comments/discussions.

    SECURITY: comment/discussion authors are returned to *every* reader of a
    thread (often anonymous). It must therefore expose ONLY the fields needed to
    render an author chip, never ``email``, ``is_backoffice_staff``, ``signup_method``
    or the raw ``details``/``profile``/``extra_metadata`` blobs that ``UserRead``
    carries. The frontend reads only id/user_uuid/username/name/avatar.
    """
    id: int
    user_uuid: str
    username: str
    first_name: str
    last_name: str
    avatar_image: Optional[str] = ""


class OrgMemberUserRead(SQLModel):
    """A member as seen by an org admin (members list, admin-token user reads).

    SECURITY: ``User`` is a global account shared across every org it joins.
    ``extra_metadata`` collects signup-field answers from *all* of those orgs,
    and ``is_backoffice_staff`` is platform-level. An org admin must see neither, so
    this view drops ``is_backoffice_staff`` and the caller filters ``extra_metadata``
    down to the keys of the viewing org's own declared signup fields (see
    ``for_org``). ``signup_method``/``last_login_at`` stay: the members table
    renders them.
    """
    id: int
    user_uuid: str
    username: str
    first_name: str
    last_name: str
    email: str
    email_verified: bool = False
    avatar_image: Optional[str] = ""
    bio: Optional[str] = ""
    details: Optional[dict] = None
    profile: Optional[dict] = None
    extra_metadata: Optional[dict] = None
    last_login_at: Optional[str] = None
    signup_method: Optional[str] = None

    @classmethod
    def for_org(cls, user, allowed_keys) -> "OrgMemberUserRead":
        """Build the view, keeping only ``allowed_keys`` of ``extra_metadata``."""
        read = cls.model_validate(user, from_attributes=True)
        meta = read.extra_metadata or {}
        keys = set(allowed_keys or ())
        read.extra_metadata = {k: v for k, v in meta.items() if k in keys}
        return read


class PublicUser(UserRead):
    pass


class UserRoleWithOrg(BaseModel):
    role: RoleRead
    org: "OrganizationRead"


class UserSession(BaseModel):
    user: UserRead
    roles: list[UserRoleWithOrg]
    # Set only while an impersonation acts as this user: who, in
    # which org, in which mode, until when (drives the web app's banner).
    impersonation: Optional[dict] = None


class AnonymousUser(SQLModel):
    id: int = 0
    user_uuid: str = "user_anonymous"
    username: str = "anonymous"

class InternalUser(SQLModel):
    id: int = 0
    user_uuid: str = "user_internal"
    username: str = "internal"


class APITokenUser(SQLModel):
    """
    Represents an authenticated API token request.
    Used to identify requests made with API tokens instead of user sessions.
    """
    id: int = 0  # Token ID
    user_uuid: str = "apitoken_user"  # Will be set to token_uuid
    username: str = "api_token"
    org_id: int  # CRITICAL: Organization scope - token can only access this org
    rights: Optional[dict] = None  # Token's rights/permissions
    token_name: str = ""
    created_by_user_id: int = 0  # User who created the token


class BackofficeAPITokenUser(SQLModel):
    """Represents an authenticated cross-org backoffice API token request.

    Deliberately NOT a subclass of APITokenUser, so existing
    ``isinstance(user, APITokenUser)`` org-scope checks continue to reject
    org tokens unchanged, while backoffice tokens are handled via their own
    type and the ``require_backoffice`` dependency.
    """
    id: int = 0  # BackofficeAPIToken.id (NOT a user id)
    user_uuid: str = "satoken_user"  # set to token_uuid
    username: str = "backoffice_api_token"
    token_name: str = ""
    created_by_user_id: int = 0  # the backoffice user who minted it


class User(UserBase, table=True):
    __table_args__ = (
        Index("ix_user_email", "email"),
        {"extend_existing": True},
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    password: str = ""
    user_uuid: str = Field(default="", index=True)
    email_verified: bool = False
    email_verified_at: Optional[str] = None
    failed_login_attempts: int = 0
    locked_until: Optional[str] = None
    last_login_at: Optional[str] = None
    last_login_ip: Optional[str] = None
    signup_method: Optional[str] = None
    # The column keeps its pre-Backoffice name for zero-downtime deploys: pods
    # still on the previous release read user.is_superadmin on every auth check
    # during a rolling update. A later expand/contract migration renames it.
    is_backoffice_staff: bool = Field(
        default=False,
        sa_column=Column("is_superadmin", Boolean, nullable=False, default=False),
    )
    password_changed_at: Optional[datetime] = Field(default=None)
    # Interface preferences (UserPreferences); kept out of UserBase so the
    # profile update endpoint can't write it.
    ui_preferences: Optional[dict] = Field(default=None, sa_column=Column(JSONB))
    creation_date: str = ""
    update_date: str = ""


# Rebuild models to resolve forward references after all classes are defined
def rebuild_models():
    from src.db.organizations import OrganizationRead  # noqa: F401
    UserRoleWithOrg.model_rebuild()
    UserSession.model_rebuild()

rebuild_models()
