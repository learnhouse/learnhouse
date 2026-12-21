import asyncio
import base64
import io
import logging
import os
import re
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, Form
from pydantic import BaseModel, Field

from typing import Optional, Union
import httpx

from config.config import get_learnhouse_config
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.users import APITokenUser, PublicUser
from src.security.auth import get_authenticated_user, resolve_acting_user_id
from src.security.features_utils.usage import check_feature_enabled
from src.security.rbac.rbac import authorization_verify_based_on_roles_and_authorship
from src.services.courses.activities.access import verify_activity_reader_access_by_uuid
from src.services.security.rate_limiting import check_rate_limit
from src.services.utils.upload_content import upload_file

logger = logging.getLogger(__name__)


router = APIRouter()

JUDGE0_TIMEOUT = 30.0

# Hard limits for batch execution. Without these a single authenticated user
# could submit an arbitrarily large `test_cases` list and fan out unbounded
# parallel requests to Judge0, exhausting connections / CPU and racking up cost.
MAX_BATCH_TEST_CASES = 50
MAX_BATCH_CONCURRENCY = 8

# Per-user throttles (per minute). Every call is a Judge0 submission (a batch is
# up to MAX_BATCH_TEST_CASES of them); a learner iterating on an exercise stays
# well below these.
EXECUTE_MAX_PER_MINUTE = 60
EXECUTE_BATCH_MAX_PER_MINUTE = 20

# Payload caps (characters). The editor imposes no limits of its own; these sit
# far above any exercise while keeping one request from shipping megabytes to
# Judge0 (or, for batches, megabytes times MAX_BATCH_TEST_CASES).
MAX_SOURCE_CODE_CHARS = 64 * 1024
MAX_STDIN_CHARS = 64 * 1024
MAX_ADDITIONAL_FILES = 20
MAX_ADDITIONAL_FILE_CHARS = 128 * 1024

# SQL language ID (Judge0)
SQL_LANGUAGE_ID = 82
# We run SQL via Python's sqlite3 module
PYTHON3_LANGUAGE_ID = 71

# Where /code/upload-sqlite stores a code block's database:
# orgs/{org}/courses/{course}/activities/{activity}/dynamic/blocks/codePlayground/{block}/{file}
_PLAYGROUND_DB_DIR = ("dynamic", "blocks", "codePlayground")
_SQLITE_DB_EXTENSIONS = (".sqlite3", ".sqlite", ".db")
_SQLITE_HEADER = b"SQLite format 3\x00"


class AdditionalFile(BaseModel):
    name: str = Field(max_length=255)
    content: str = Field(max_length=MAX_ADDITIONAL_FILE_CHARS)


class ExecuteRequest(BaseModel):
    language_id: int
    # The activity the code runs in; optional only when sqlite_db_path names it.
    activity_uuid: Optional[str] = Field(default=None, max_length=255)
    source_code: str = Field(max_length=MAX_SOURCE_CODE_CHARS)
    stdin: str = Field(default="", max_length=MAX_STDIN_CHARS)
    sqlite_db_path: Optional[str] = Field(default=None, max_length=1024)
    additional_files: Optional[list[AdditionalFile]] = Field(default=None, max_length=MAX_ADDITIONAL_FILES)


class TestCase(BaseModel):
    id: str = Field(max_length=255)
    label: str = Field(max_length=1024)
    stdin: str = Field(max_length=MAX_STDIN_CHARS)
    expected_stdout: str = Field(max_length=MAX_STDIN_CHARS)


class ExecuteBatchRequest(BaseModel):
    language_id: int
    activity_uuid: Optional[str] = Field(default=None, max_length=255)
    source_code: str = Field(max_length=MAX_SOURCE_CODE_CHARS)
    test_cases: list[TestCase]
    sqlite_db_path: Optional[str] = Field(default=None, max_length=1024)
    additional_files: Optional[list[AdditionalFile]] = Field(default=None, max_length=MAX_ADDITIONAL_FILES)


def _get_judge0_config():
    config = get_learnhouse_config()
    if not config.judge0_config:
        raise HTTPException(
            status_code=503,
            detail="Code execution is not configured. Set LEARNHOUSE_JUDGE0_API_URL.",
        )
    return config.judge0_config


def _judge0_headers(judge0_cfg) -> dict:
    headers = {"Content-Type": "application/json"}
    if judge0_cfg.client_id:
        headers["X-Judge0-Client-ID"] = judge0_cfg.client_id
    if judge0_cfg.client_secret:
        headers["X-Judge0-Client-Secret"] = judge0_cfg.client_secret
    return headers


def _wrap_sql_in_python(sql: str) -> str:
    """Wrap raw SQL in a Python script that executes it against db.sqlite3.

    The SQL is base64-encoded so no user input is interpolated into the
    generated source code, eliminating the triple-quote injection vector.
    """
    import base64
    encoded = base64.b64encode(sql.encode()).decode()
    # The caller's additional files are unpacked next to this script, so drop
    # the script directory from the import path first: a user-supplied
    # sqlite3.py or base64.py must not stand in for the stdlib module.
    return f"""import sys
sys.path[:] = [p for p in sys.path[1:] if p not in ('', '.')]
import sqlite3, base64

sql = base64.b64decode('{encoded}').decode()
conn = sqlite3.connect('db.sqlite3')
cursor = conn.cursor()

for statement in sql.strip().split(';'):
    statement = statement.strip()
    if not statement:
        continue
    cursor.execute(statement)
    if cursor.description:
        cols = [d[0] for d in cursor.description]
        print('|'.join(cols))
        for row in cursor.fetchall():
            print('|'.join(str(v) for v in row))

conn.close()
"""


def _validate_storage_path(file_path: str) -> str:
    """Validate and sanitize a storage file path to prevent path traversal."""
    if '..' in file_path or file_path.startswith('/') or '\x00' in file_path:
        raise HTTPException(status_code=400, detail="Invalid file path")
    normalized = file_path.replace('\\', '/')
    if '..' in normalized:
        raise HTTPException(status_code=400, detail="Invalid file path")
    full_path = f"content/{normalized}"
    # Resolve to absolute and verify containment within content/
    base_real = os.path.realpath("content")
    full_real = os.path.realpath(full_path)
    try:
        if os.path.commonpath([base_real, full_real]) != base_real:
            raise HTTPException(status_code=400, detail="Invalid file path")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path")
    return full_path


def _sqlite_path_owner(file_path: str) -> tuple[str, str]:
    """
    Extract (course_uuid, activity_uuid) from a sqlite storage path so the
    reader gate runs before the file is read into the Judge0 sandbox.

    Expected layout: ``orgs/{org_uuid}/courses/{course_uuid}/activities/{activity_uuid}/...``
    (the only layout /code/upload-sqlite writes).
    """
    parts = file_path.replace('\\', '/').strip('/').split('/')
    if len(parts) < 7 or parts[0] != 'orgs' or parts[2] != 'courses' or parts[4] != 'activities':
        raise HTTPException(
            status_code=400,
            detail="sqlite_db_path must reference an activity under orgs/{org_uuid}/courses/{course_uuid}/activities/{activity_uuid}/...",
        )
    course_uuid, activity_uuid = parts[3], parts[5]
    if not course_uuid.startswith('course_'):
        raise HTTPException(status_code=400, detail="Invalid course_uuid in sqlite_db_path")
    if not activity_uuid.startswith('activity_'):
        raise HTTPException(status_code=400, detail="Invalid activity_uuid in sqlite_db_path")
    return course_uuid, activity_uuid


def _canonical_sqlite_path(file_path: str) -> str:
    """Bind course authorization and file reads to the same storage path.

    A symlink inside ``content/`` can point into another course without
    escaping the storage root. Resolve it before extracting the course UUID
    so access is checked for the file's actual owner.
    """
    storage_path = _validate_storage_path(file_path)
    config = get_learnhouse_config()
    if config.hosting_config.content_delivery.type == "filesystem":
        base_real = os.path.realpath("content")
        resolved = os.path.realpath(storage_path)
        return os.path.relpath(resolved, base_real).replace(os.sep, "/")
    return storage_path.removeprefix("content/")


async def _require_course_access(
    request: Request,
    current_user: Union[PublicUser, APITokenUser],
    course_uuid: str,
    action: str,
    db_session: AsyncSession,
) -> None:
    """
    Verify the caller has the requested RBAC action on the given course.

    API tokens are not permitted here: code execution / sqlite upload are
    interactive features tied to an authenticated user's course access.
    """
    if isinstance(current_user, APITokenUser):
        raise HTTPException(
            status_code=403,
            detail="API tokens cannot use code execution or playground uploads",
        )
    await authorization_verify_based_on_roles_and_authorship(
        request, current_user.id, action, course_uuid, db_session
    )


async def _require_sqlite_reader(
    request: Request,
    current_user: Union[PublicUser, APITokenUser],
    sqlite_path: str,
    db_session: AsyncSession,
):
    """The caller must be able to consume the activity that owns the sqlite
    file (drafts, locks and paywall included), not just read its course."""
    if isinstance(current_user, APITokenUser):
        raise HTTPException(
            status_code=403,
            detail="API tokens cannot use code execution or playground uploads",
        )
    course_uuid, activity_uuid = _sqlite_path_owner(sqlite_path)
    return await verify_activity_reader_access_by_uuid(
        request, activity_uuid, current_user, db_session, course_uuid=course_uuid, files=True
    )


def _require_playground_db_path(sqlite_path: str) -> None:
    """Only a code block's uploaded database may be mounted for a SQL run.

    Any other file under the activity (assignment solutions, other learners'
    submissions, reference files) would otherwise be shipped into the sandbox
    as ``db.sqlite3`` and read back by the caller's code.
    """
    parts = sqlite_path.split('/')
    if (
        len(parts) != 11
        or not all(parts)
        or tuple(parts[6:9]) != _PLAYGROUND_DB_DIR
        or not parts[10].lower().endswith(_SQLITE_DB_EXTENSIONS)
    ):
        raise HTTPException(
            status_code=400,
            detail="sqlite_db_path must reference a code block database",
        )


async def _authorize_execution(
    request: Request,
    current_user: Union[PublicUser, APITokenUser],
    activity_uuid: Optional[str],
    language_id: int,
    sqlite_db_path: Optional[str],
    db_session: AsyncSession,
) -> Optional[str]:
    """Tie a run to an activity the caller can open, in an org that has
    courses enabled, so an account can't use Judge0 outside course content.

    Returns the canonical sqlite path when a database will be mounted.
    """
    sqlite_path = None
    if language_id == SQL_LANGUAGE_ID and sqlite_db_path:
        # Authorize against the activity that owns the sqlite file, which may
        # differ from activity_uuid (a block copied from another activity):
        # what gets mounted is that activity's file, so its gate and its org's
        # plan apply.
        sqlite_path = _canonical_sqlite_path(sqlite_db_path)
        activity, _course = await _require_sqlite_reader(
            request, current_user, sqlite_path, db_session
        )
        _require_playground_db_path(sqlite_path)
    elif activity_uuid:
        activity, _course = await verify_activity_reader_access_by_uuid(
            request, activity_uuid, current_user, db_session
        )
    else:
        raise HTTPException(status_code=400, detail="activity_uuid is required")
    await check_feature_enabled("courses", activity.org_id, db_session)
    return sqlite_path


def _load_sqlite_db(sqlite_path: str) -> bytes:
    db_bytes = _read_storage_file(sqlite_path)
    if not db_bytes.startswith(_SQLITE_HEADER):
        raise HTTPException(status_code=400, detail="sqlite_db_path is not a SQLite database")
    return db_bytes


def _check_execution_caller(current_user, scope: str, max_per_minute: int) -> None:
    # Code execution is an interactive learner feature; an API token would let
    # an integration drive the Judge0 sandbox on the org's behalf.
    if isinstance(current_user, APITokenUser):
        raise HTTPException(
            status_code=403,
            detail="API tokens cannot use code execution or playground uploads",
        )
    is_allowed, _count, retry_after = check_rate_limit(
        key=f"{scope}:{resolve_acting_user_id(current_user)}",
        max_attempts=max_per_minute,
        window_seconds=60,
    )
    if not is_allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many code executions. Please wait a moment and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def _read_storage_file(file_path: str) -> bytes:
    """Read a file from storage (filesystem or S3)."""
    config = get_learnhouse_config()
    content_delivery = config.hosting_config.content_delivery.type
    safe_path = _validate_storage_path(file_path)

    if content_delivery == "filesystem":
        # Resolve to canonical absolute path and re-verify containment (CodeQL requires
        # the realpath check to be visible immediately before the file operation).
        base_real = os.path.realpath("content")
        resolved = os.path.realpath(safe_path)  # noqa: S108
        try:
            if os.path.commonpath([base_real, resolved]) != base_real:
                raise HTTPException(status_code=400, detail="Invalid file path")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid file path")
        if not os.path.isfile(resolved):
            raise HTTPException(status_code=404, detail="SQLite database file not found")
        with open(resolved, "rb") as f:
            return f.read()
    elif content_delivery == "s3api":
        import boto3
        from botocore.exceptions import ClientError

        s3 = boto3.client(
            "s3",
            endpoint_url=config.hosting_config.content_delivery.s3api.endpoint_url,
        )
        bucket = config.hosting_config.content_delivery.s3api.bucket_name or "learnhouse-media"
        try:
            response = s3.get_object(Bucket=bucket, Key=safe_path)
            return response["Body"].read()
        except ClientError:
            raise HTTPException(status_code=404, detail="SQLite database file not found")
    else:
        raise HTTPException(status_code=500, detail="Unknown storage backend")


def _make_additional_files_zip(
    db_bytes: bytes | None = None,
    text_files: list[dict] | None = None,
) -> str:
    """Create a base64-encoded zip containing optional SQLite db and/or text files."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if db_bytes:
            zf.writestr("db.sqlite3", db_bytes)
        if text_files:
            for f in text_files:
                zf.writestr(f["name"], f["content"])
    return base64.b64encode(buf.getvalue()).decode("ascii")


# Submission fields Judge0 returns base64-encoded. Without base64 it refuses
# any submission whose output is not valid UTF-8.
_JUDGE0_ENCODED_FIELDS = ("stdout", "stderr", "compile_output", "message")


def _b64encode(text: str) -> str:
    return base64.b64encode(text.encode()).decode("ascii")


def _b64decode(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return base64.b64decode(value).decode("utf-8", errors="replace")


async def _submit_single(
    judge0_cfg,
    language_id: int,
    source_code: str,
    stdin: str,
    additional_files: Optional[str] = None,
) -> dict:
    """Single submission with wait=true."""
    url = f"{judge0_cfg.api_url}/submissions?base64_encoded=true&wait=true"
    payload = {
        "language_id": language_id,
        "source_code": _b64encode(source_code),
        "stdin": _b64encode(stdin),
    }
    if additional_files:
        payload["additional_files"] = additional_files
    headers = _judge0_headers(judge0_cfg)
    logger.info(f"Judge0 POST {url} headers={list(headers.keys())}")
    async with httpx.AsyncClient(timeout=JUDGE0_TIMEOUT) as client:
        resp = await client.post(url, json=payload, headers=headers)
        logger.info(f"Judge0 response: status={resp.status_code}")
        if resp.status_code not in (200, 201):
            logger.error(f"Judge0 error: {resp.text}")
            raise HTTPException(status_code=resp.status_code, detail=f"Judge0 error: {resp.text}")
        result = resp.json()
    for field in _JUDGE0_ENCODED_FIELDS:
        if field in result:
            result[field] = _b64decode(result[field])
    return result


@router.post(
    "/execute",
    summary="Execute a code snippet",
    description="Submit a single code snippet to the Judge0 sandbox and return its result. The run must belong to an activity the caller can open (activity_uuid, or the activity owning sqlite_db_path). Supports SQL execution via a code block's SQLite database; API tokens are not permitted for this endpoint.",
    responses={
        200: {"description": "Judge0 submission result for the executed code."},
        400: {"description": "Missing activity_uuid, or invalid sqlite_db_path or file path"},
        401: {"description": "Authentication required"},
        402: {"description": "The activity requires a purchase"},
        403: {"description": "API tokens not permitted, no access to the activity, or courses disabled for the organization"},
        404: {"description": "Activity or SQLite database file not found"},
        429: {"description": "Too many code executions"},
        503: {"description": "Code execution is not configured on this instance"},
    },
)
async def execute_code(
    request: Request,
    body: ExecuteRequest,
    current_user: Union[PublicUser, APITokenUser] = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    judge0_cfg = _get_judge0_config()
    _check_execution_caller(current_user, "code_execute", EXECUTE_MAX_PER_MINUTE)
    sqlite_path = await _authorize_execution(
        request, current_user, body.activity_uuid, body.language_id,
        body.sqlite_db_path, db_session,
    )

    language_id = body.language_id
    source_code = body.source_code
    additional_files_b64 = None

    zip_files = None
    if body.additional_files:
        zip_files = [{"name": f.name, "content": f.content} for f in body.additional_files]

    if sqlite_path:
        db_bytes = _load_sqlite_db(sqlite_path)
        language_id = PYTHON3_LANGUAGE_ID
        source_code = _wrap_sql_in_python(body.source_code)
        additional_files_b64 = _make_additional_files_zip(db_bytes=db_bytes, text_files=zip_files)
    elif zip_files:
        additional_files_b64 = _make_additional_files_zip(text_files=zip_files)

    result = await _submit_single(
        judge0_cfg, language_id, source_code, body.stdin, additional_files_b64
    )
    return result


@router.post(
    "/execute-batch",
    summary="Execute code against a batch of test cases",
    description="Run a code snippet against multiple test cases in parallel and return per-test pass/fail results. The run must belong to an activity the caller can open (activity_uuid, or the activity owning sqlite_db_path). Supports SQL execution via a code block's SQLite database; API tokens are not permitted.",
    responses={
        200: {"description": "Per-test execution results for the submitted code."},
        400: {"description": "Missing activity_uuid, or invalid sqlite_db_path or file path"},
        401: {"description": "Authentication required"},
        402: {"description": "The activity requires a purchase"},
        403: {"description": "API tokens not permitted, no access to the activity, or courses disabled for the organization"},
        404: {"description": "Activity or SQLite database file not found"},
        429: {"description": "Too many code executions"},
        503: {"description": "Code execution is not configured on this instance"},
    },
)
async def execute_batch(
    request: Request,
    body: ExecuteBatchRequest,
    current_user: Union[PublicUser, APITokenUser] = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    judge0_cfg = _get_judge0_config()
    _check_execution_caller(current_user, "code_execute_batch", EXECUTE_BATCH_MAX_PER_MINUTE)

    if len(body.test_cases) > MAX_BATCH_TEST_CASES:
        raise HTTPException(
            status_code=400,
            detail=f"Too many test cases (max {MAX_BATCH_TEST_CASES})",
        )
    sqlite_path = await _authorize_execution(
        request, current_user, body.activity_uuid, body.language_id,
        body.sqlite_db_path, db_session,
    )

    language_id = body.language_id
    source_code = body.source_code
    additional_files_b64 = None

    zip_files = None
    if body.additional_files:
        zip_files = [{"name": f.name, "content": f.content} for f in body.additional_files]

    if sqlite_path:
        db_bytes = _load_sqlite_db(sqlite_path)
        language_id = PYTHON3_LANGUAGE_ID
        source_code = _wrap_sql_in_python(body.source_code)
        additional_files_b64 = _make_additional_files_zip(db_bytes=db_bytes, text_files=zip_files)
    elif zip_files:
        additional_files_b64 = _make_additional_files_zip(text_files=zip_files)

    # Bound how many submissions hit Judge0 simultaneously.
    semaphore = asyncio.Semaphore(MAX_BATCH_CONCURRENCY)

    async def run_test(tc: TestCase) -> dict:
        async with semaphore:
            r = await _submit_single(
                judge0_cfg, language_id, source_code, tc.stdin, additional_files_b64
            )
        status = r.get("status", {})
        # Normalize both outputs before comparing:
        # - splitlines handles \n, \r\n, and \r equivalently
        # - rstrip each line removes accidental trailing spaces / tabs /
        #   carriage returns (a very common source of false failures when a
        #   teacher types the expected value in a textarea)
        # - drop trailing empty lines so `print("x")` (outputs "x\n") matches
        #   `x` with or without a trailing newline in the expected field
        # We intentionally preserve leading whitespace on each line so that
        # indentation-sensitive tests (trees, tables, Python REPL output)
        # still work correctly.
        def normalize_output(s: str | None) -> str:
            if not s:
                return ""
            lines = [line.rstrip() for line in s.splitlines()]
            while lines and lines[-1] == "":
                lines.pop()
            return "\n".join(lines)

        actual = normalize_output(r.get("stdout"))
        expected = normalize_output(tc.expected_stdout)
        passed = status.get("id") == 3 and actual == expected
        return {
            "id": tc.id,
            "label": tc.label,
            "passed": passed,
            "actual_stdout": r.get("stdout"),
            "expected_stdout": tc.expected_stdout,
            "stderr": r.get("stderr"),
            "compile_output": r.get("compile_output"),
            "status": status,
            "time": r.get("time"),
            "memory": r.get("memory"),
        }

    results = await asyncio.gather(*[run_test(tc) for tc in body.test_cases])
    return {"results": list(results)}


@router.post(
    "/upload-sqlite",
    summary="Upload a SQLite database for a code playground block",
    description="Upload a SQLite database file for a code playground block. Requires an authenticated user with update permission on the target course; API tokens are not permitted.",
    responses={
        200: {"description": "Uploaded file path and original filename."},
        400: {"description": "Invalid course_uuid or file path"},
        401: {"description": "Authentication required"},
        403: {"description": "API tokens not permitted, or no update access to the course"},
        404: {"description": "Course not found, or the activity is not in it"},
    },
)
async def upload_sqlite_db(
    request: Request,
    file_object: UploadFile,
    activity_uuid: str = Form(),
    block_id: str = Form(),
    org_uuid: str = Form(),
    course_uuid: str = Form(),
    current_user: Union[PublicUser, APITokenUser] = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    """Upload a SQLite database file for a code playground block.

    SECURITY: Requires authentication and update permission on the target
    course; otherwise an attacker could overwrite any course's playground DB.
    """
    if not course_uuid.startswith("course_"):
        raise HTTPException(status_code=400, detail="Invalid course_uuid")

    _SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9_-]+$")
    for _label, _value in (
        ("org_uuid", org_uuid),
        ("activity_uuid", activity_uuid),
        ("block_id", block_id),
    ):
        if not _value or not _SAFE_SEGMENT.match(_value):
            raise HTTPException(status_code=400, detail=f"Invalid {_label}")

    await _require_course_access(request, current_user, course_uuid, "update", db_session)

    from sqlmodel import select
    from src.db.courses.courses import Course
    from src.db.organizations import Organization

    course_org_uuid = (
        await db_session.execute(
            select(Organization.org_uuid)
            .join(Course, Course.org_id == Organization.id)
            .where(Course.course_uuid == course_uuid)
        )
    ).scalars().first()
    if course_org_uuid is None:
        raise HTTPException(status_code=404, detail="Course not found")
    if course_org_uuid != org_uuid:
        raise HTTPException(status_code=400, detail="org_uuid does not match course organization")

    from src.db.courses.activities import Activity

    activity_course_uuid = (
        await db_session.execute(
            select(Course.course_uuid)
            .join(Activity, Activity.course_id == Course.id)
            .where(Activity.activity_uuid == activity_uuid)
        )
    ).scalars().first()
    if activity_course_uuid != course_uuid:
        raise HTTPException(status_code=404, detail="Activity not found in this course")

    directory = f"courses/{course_uuid}/activities/{activity_uuid}/dynamic/blocks/codePlayground/{block_id}"

    filename = await upload_file(
        file=file_object,
        directory=directory,
        type_of_dir="orgs",
        uuid=org_uuid,
        allowed_types=["database"],
        filename_prefix="sqlite_db",
    )

    file_path = f"orgs/{org_uuid}/{directory}/{filename}"

    return {
        "file_path": file_path,
        "file_name": file_object.filename,
    }
