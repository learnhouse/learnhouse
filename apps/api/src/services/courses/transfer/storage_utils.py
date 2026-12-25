"""
Storage utilities for course transfer operations.
Handles file operations for both local filesystem and S3/R2 cloud storage.

Follows the same pattern as upload_content.py and frontend media.ts:
- When content_delivery is "filesystem", files are on local filesystem
- When content_delivery is "s3api", files are on S3/R2 (and may also be local)
"""

import functools
import logging
import os
import threading
from typing import Optional
import boto3
import botocore.config
from botocore.exceptions import ClientError, NoCredentialsError
from config.config import get_learnhouse_config

logger = logging.getLogger(__name__)

# Cached S3 client (thread-safe)
_s3_client = None
_s3_client_lock = threading.Lock()

_CONTENT_ROOT = "content"


def _validate_local_path(file_path: str) -> Optional[str]:
    """Validate a local filesystem path for reading.

    Rejects NUL bytes, ``..`` traversal components and absolute paths, then
    verifies the resolved real path stays within the content root. Returns the
    path to open on success, or None if the path is unsafe / out of bounds
    (callers treat None as "not found").
    """
    if not file_path or "\x00" in file_path:
        return None

    normalized = file_path.replace("\\", "/")

    if normalized.startswith("/") or os.path.isabs(file_path):
        return None
    if ".." in normalized.split("/"):
        return None

    base_real = os.path.realpath(_CONTENT_ROOT)
    full_real = os.path.realpath(file_path)
    try:
        if os.path.commonpath([base_real, full_real]) != base_real:
            return None
    except ValueError:
        return None

    # Return the canonicalized, containment-checked path (not the original
    # tainted string) so callers open the validated path.
    return full_real


@functools.cache
def get_content_delivery_type() -> str:
    """Get the configured content delivery type (cached; config doesn't change at runtime)."""
    learnhouse_config = get_learnhouse_config()
    return learnhouse_config.hosting_config.content_delivery.type


def get_storage_client():
    """
    Get boto3 S3 client if S3 is configured, otherwise return None.
    Caches the client for reuse across calls.
    """
    global _s3_client
    if get_content_delivery_type() != "s3api":
        return None

    if _s3_client is not None:
        return _s3_client

    with _s3_client_lock:
        if _s3_client is not None:
            return _s3_client
        learnhouse_config = get_learnhouse_config()
        # Cloudflare R2 requires SigV4 and the "auto" region; without this,
        # botocore falls back to SigV2 for presigned URLs (the legacy
        # AWSAccessKeyId/Signature/Expires form), which R2 rejects with 401.
        # Overridable via LEARNHOUSE_S3_API_REGION (or the standard AWS region
        # variables the upload client already reads) for real AWS S3 / MinIO,
        # which validate the region against the endpoint.
        region = (
            os.environ.get("LEARNHOUSE_S3_API_REGION")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "auto"
        )
        _s3_client = boto3.client(
            "s3",
            endpoint_url=learnhouse_config.hosting_config.content_delivery.s3api.endpoint_url,
            region_name=region,
            config=botocore.config.Config(
                signature_version="s3v4",
                connect_timeout=10,
                read_timeout=60,
                retries={"max_attempts": 2},
            ),
        )
        return _s3_client


@functools.cache
def get_s3_bucket_name() -> str:
    """Get the S3 bucket name from config (cached; config doesn't change at runtime)."""
    learnhouse_config = get_learnhouse_config()
    return learnhouse_config.hosting_config.content_delivery.s3api.bucket_name or "learnhouse-media"


@functools.cache
def is_s3_enabled() -> bool:
    """Check if S3 storage is enabled (cached)."""
    return get_content_delivery_type() == "s3api"


# Presigned-URL lifetime (24h). Must stay comfortably longer than the redirect
# Cache-Control window (see stream.py) so a browser-cached 302 never points at
# an already-expired URL. 24h TTL + 6h cache leaves ≥18h of validity margin.
PRESIGNED_URL_TTL_SECONDS = 24 * 60 * 60

# Reuse window for a link signed with temporary credentials (an IAM role).
# Such a link stops working when the credentials expire, whatever its own
# lifetime says. botocore renews them at least 10 minutes before they expire,
# so a fresh link always has longer than this left.
TEMPORARY_LINK_REUSE_SECONDS = 5 * 60


def presigned_url_reuse_seconds(url: str, default: int) -> int:
    """
    How long a browser may reuse a presigned URL: ``default`` for fixed access
    keys, a short window when the URL was signed with temporary credentials.
    """
    if "X-Amz-Security-Token=" in url:
        return min(default, TEMPORARY_LINK_REUSE_SECONDS)
    return default


def generate_presigned_get_url(
    s3_key: str, expires_in: int = PRESIGNED_URL_TTL_SECONDS
) -> Optional[str]:
    """
    Generate a presigned GET URL for an object so the browser can fetch it
    directly from S3/R2 (with native HTTP Range support) instead of proxying
    every byte through the API.

    Returns None when S3 is not enabled, the client is unavailable, or signing
    fails; callers fall back to streaming the file through the API.
    """
    if not is_s3_enabled():
        return None

    s3_client = get_storage_client()
    if not s3_client:
        return None

    try:
        return s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": get_s3_bucket_name(), "Key": s3_key},
            ExpiresIn=expires_in,
        )
    except Exception as e:
        logger.error("Failed to presign URL for %s: %s", s3_key, e)
        return None


def read_file_content(file_path: str) -> Optional[bytes]:
    """
    Read file content based on configured content delivery type.

    - If content_delivery is "filesystem", reads from local filesystem
    - If content_delivery is "s3api", reads from S3

    Args:
        file_path: Relative path to the file (e.g., "content/orgs/org_xxx/courses/...")

    Returns:
        File content as bytes, or None if not found
    """
    content_delivery = get_content_delivery_type()

    if content_delivery == "s3api":
        # Read from S3
        s3_client = get_storage_client()
        if s3_client:
            try:
                response = s3_client.get_object(
                    Bucket=get_s3_bucket_name(),
                    Key=file_path,
                )
                return response['Body'].read()
            except ClientError as e:
                error_code = e.response.get('Error', {}).get('Code', '')
                if error_code == 'NoSuchKey':
                    return None
                logger.error("S3 error reading %s: %s", file_path, e)
                return None
            except NoCredentialsError:
                logger.error("S3 credentials not configured")
                return None
            except Exception as e:
                logger.error("Error reading from S3: %s", e)
                return None
        return None
    else:
        safe_path = _validate_local_path(file_path)
        if safe_path is None:
            logger.warning("Rejected unsafe local file path: %s", file_path)
            return None
        if os.path.isfile(safe_path):
            with open(safe_path, 'rb') as f:
                return f.read()
        return None


def write_file_content(file_path: str, content: bytes) -> bool:
    """Write a file under the content root (filesystem or S3).

    Counterpart of :func:`read_file_content`. Returns False when the path is
    unsafe or the write fails.
    """
    if get_content_delivery_type() == "s3api":
        return upload_to_s3(file_path, content)
    safe_path = _validate_local_path(file_path)
    if safe_path is None:
        logger.warning("Rejected unsafe local file path: %s", file_path)
        return False
    try:
        os.makedirs(os.path.dirname(safe_path), exist_ok=True)
        with open(safe_path, "wb") as f:
            f.write(content)
        return True
    except OSError as e:
        logger.error("Error writing %s: %s", file_path, e)
        return False


def file_exists(file_path: str) -> bool:
    """
    Check if file exists based on configured content delivery type.

    Args:
        file_path: Relative path to the file

    Returns:
        True if file exists, False otherwise
    """
    content_delivery = get_content_delivery_type()

    if content_delivery == "s3api":
        # Check S3
        s3_client = get_storage_client()
        if s3_client:
            try:
                s3_client.head_object(
                    Bucket=get_s3_bucket_name(),
                    Key=file_path,
                )
                return True
            except ClientError:
                return False
            except Exception:
                return False
        return False
    else:
        # Check local filesystem
        return os.path.exists(file_path)


def list_directory(dir_path: str) -> list[str]:
    """
    List files in a directory based on configured content delivery type.

    Args:
        dir_path: Relative path to the directory

    Returns:
        List of file names (not full paths)
    """
    content_delivery = get_content_delivery_type()

    if content_delivery == "s3api":
        # List from S3
        files = []
        s3_client = get_storage_client()
        if s3_client:
            try:
                # Ensure path ends with /
                prefix = dir_path if dir_path.endswith('/') else dir_path + '/'

                paginator = s3_client.get_paginator('list_objects_v2')
                for page in paginator.paginate(Bucket=get_s3_bucket_name(), Prefix=prefix, Delimiter='/'):
                    # Get files (not subdirectories)
                    for obj in page.get('Contents', []):
                        key = obj['Key']
                        # Extract filename from path
                        if key.startswith(prefix):
                            filename = key[len(prefix):]
                            if '/' not in filename and filename:  # Only direct files, not in subdirs
                                files.append(filename)
            except ClientError:
                pass
            except Exception as e:
                logger.error("Error listing S3 directory: %s", e)
        return files
    else:
        # List from local filesystem (files only, matching S3 behavior)
        if os.path.exists(dir_path) and os.path.isdir(dir_path):
            return [
                f for f in os.listdir(dir_path)
                if os.path.isfile(os.path.join(dir_path, f))
            ]
        return []


def walk_directory(base_path: str):
    """
    Walk through a directory tree based on configured content delivery type.
    Yields (root, dirs, files) tuples similar to os.walk.

    Args:
        base_path: Relative path to the base directory

    Yields:
        (root, dirs, files) tuples
    """
    content_delivery = get_content_delivery_type()

    if content_delivery == "s3api":
        # Walk S3
        all_paths = set()
        s3_client = get_storage_client()

        if s3_client:
            try:
                prefix = base_path if base_path.endswith('/') else base_path + '/'

                paginator = s3_client.get_paginator('list_objects_v2')
                for page in paginator.paginate(Bucket=get_s3_bucket_name(), Prefix=prefix):
                    for obj in page.get('Contents', []):
                        key = obj['Key']
                        if key.startswith(prefix):
                            rel_path = key[len(prefix):]
                            if rel_path:
                                all_paths.add(rel_path)
            except ClientError:
                pass
            except Exception as e:
                logger.error("Error walking S3 directory: %s", e)

        if not all_paths:
            return

        # Build directory structure from all paths
        dir_files = {}  # dir_path -> set of filenames
        all_dirs = set()

        for rel_path in all_paths:
            parts = rel_path.split('/')
            filename = parts[-1]
            dir_rel_path = '/'.join(parts[:-1]) if len(parts) > 1 else ''

            # Add all parent directories
            for i in range(len(parts) - 1):
                parent = '/'.join(parts[:i+1])
                all_dirs.add(parent)

            # Add file to its directory
            if dir_rel_path not in dir_files:
                dir_files[dir_rel_path] = set()
            dir_files[dir_rel_path].add(filename)

        # Every root we yield is a storage key prefix, so it stays '/'-joined
        # regardless of the host os.sep, and a caller-supplied trailing '/'
        # must not turn into a doubled separator further down.
        posix_base = base_path.replace(os.sep, '/').rstrip('/')

        # Yield root first
        root_files = dir_files.get('', set())
        root_subdirs = sorted([d for d in all_dirs if '/' not in d and d])
        if root_files or root_subdirs:
            yield posix_base, root_subdirs, sorted(root_files)

        # Yield subdirectories
        for dir_rel in sorted(all_dirs):
            dir_path = f"{posix_base}/{dir_rel}"
            files = sorted(dir_files.get(dir_rel, set()))
            # Find immediate subdirs
            subdirs = sorted([
                d.split('/')[len(dir_rel.split('/'))]
                for d in all_dirs
                if d.startswith(dir_rel + '/') and d.count('/') == dir_rel.count('/') + 1
            ])
            yield dir_path, subdirs, files
    else:
        # Walk local filesystem
        if os.path.exists(base_path):
            for root, dirs, files in os.walk(base_path):
                yield root.replace(os.sep, "/"), dirs, files


def upload_to_s3(file_path: str, content: bytes) -> bool:
    """
    Upload file content to S3 if configured.

    Args:
        file_path: Relative path for the file
        content: File content as bytes

    Returns:
        True if uploaded successfully, False otherwise
    """
    s3_client = get_storage_client()
    if not s3_client:
        return False

    try:
        s3_client.put_object(
            Bucket=get_s3_bucket_name(),
            Key=file_path,
            Body=content,
        )
        return True
    except ClientError as e:
        logger.error("S3 upload error for %s: %s", file_path, e)
        return False
    except Exception as e:
        logger.error("Error uploading to S3: %s", e)
        return False


MIME_TYPES_BY_EXT = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
    ".m4s": "video/iso.segment",
}


def _mime_type_for_key(key: str) -> str:
    """Guess MIME type from an S3 key's extension."""
    ext = os.path.splitext(key)[1].lower()
    return MIME_TYPES_BY_EXT.get(ext, "application/octet-stream")


def upload_file_to_s3(s3_key: str, local_path: str) -> bool:
    """
    Upload a local file to S3 using multipart upload (streams from disk,
    no full-file memory load). Boto3 automatically uses multipart for
    files above its threshold (~8MB). Sets Content-Type from extension.
    """
    s3_client = get_storage_client()
    if not s3_client:
        return False

    try:
        s3_client.upload_file(
            Filename=local_path,
            Bucket=get_s3_bucket_name(),
            Key=s3_key,
            ExtraArgs={"ContentType": _mime_type_for_key(s3_key)},
        )
        return True
    except ClientError as e:
        logger.error("S3 upload error for %s: %s", s3_key, e)
        return False
    except Exception as e:
        logger.error("Error uploading to S3: %s", e)
        return False


def download_file_from_s3(s3_key: str, local_path: str) -> bool:
    """
    Download a file from S3 to a local path (streams to disk, no full-file
    memory load). Creates parent directories as needed.
    """
    s3_client = get_storage_client()
    if not s3_client:
        return False

    try:
        parent_dir = os.path.dirname(local_path)
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
        s3_client.download_file(
            Bucket=get_s3_bucket_name(),
            Key=s3_key,
            Filename=local_path,
        )
        return True
    except ClientError as e:
        logger.error("S3 download error for %s: %s", s3_key, e)
        return False
    except Exception as e:
        logger.error("Error downloading from S3: %s", e)
        return False


def delete_storage_directory(dir_path: str) -> bool:
    """
    Delete an entire directory from storage (S3 or local filesystem).

    Args:
        dir_path: Relative path to the directory

    Returns:
        True if deleted successfully, False otherwise
    """
    import shutil

    content_delivery = get_content_delivery_type()
    success = True

    if content_delivery == "s3api":
        s3_client = get_storage_client()
        if s3_client:
            bucket = get_s3_bucket_name()
            prefix = dir_path if dir_path.endswith('/') else dir_path + '/'
            try:
                paginator = s3_client.get_paginator('list_objects_v2')
                for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                    objects = page.get('Contents', [])
                    if objects:
                        delete_keys = [{'Key': obj['Key']} for obj in objects]
                        s3_client.delete_objects(
                            Bucket=bucket,
                            Delete={'Objects': delete_keys},
                        )
            except Exception as e:
                logger.error("Error deleting S3 directory %s: %s", dir_path, e)
                success = False

    # Also clean up local directory if it exists
    if os.path.exists(dir_path):
        try:
            shutil.rmtree(dir_path, ignore_errors=True)
        except Exception:
            pass

    return success


def delete_storage_file(file_path: str) -> bool:
    """
    Delete a single file from storage (S3 or local filesystem).

    Args:
        file_path: Relative path to the file

    Returns:
        True if deleted successfully, False otherwise
    """
    content_delivery = get_content_delivery_type()

    if content_delivery == "s3api":
        s3_client = get_storage_client()
        if s3_client:
            try:
                s3_client.delete_object(
                    Bucket=get_s3_bucket_name(),
                    Key=file_path,
                )
            except Exception as e:
                logger.error("Error deleting S3 file %s: %s", file_path, e)
                return False

    # Also clean up local file if it exists
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except Exception as e:
            logger.error("Error deleting local file %s: %s", file_path, e)

    return True


def upload_directory_to_s3(local_dir: str, s3_prefix: str) -> bool:
    """
    Upload an entire directory to S3 if configured.
    Uses multipart streaming uploads to avoid loading large files into memory.

    Args:
        local_dir: Local directory path
        s3_prefix: S3 prefix path

    Returns:
        True if all uploads successful, False if any failed
    """
    if not is_s3_enabled():
        return True  # Not an error, just not configured

    if not os.path.exists(local_dir):
        return True

    success = True
    for root, dirs, files in os.walk(local_dir):
        for filename in files:
            local_path = os.path.join(root, filename)
            rel_path = os.path.relpath(local_path, local_dir)
            s3_path = f"{s3_prefix}/{rel_path}".replace('\\', '/')

            if not upload_file_to_s3(s3_path, local_path):
                success = False

    return success


def upload_directory_to_s3_parallel(
    local_dir: str,
    s3_prefix: str,
    max_workers: int = 8,
    stop: Optional[threading.Event] = None,
) -> bool:
    """
    Upload an entire directory to S3 with concurrent per-file uploads.

    Same contract as upload_directory_to_s3, but uploads files in parallel:
    for directories with many files (e.g. extracted SCORM packages) sequential
    per-file round-trips dominate the wall clock. The cached boto3 client is
    thread-safe.

    ``stop`` lets the caller abandon the upload: once set, files not yet started
    are skipped and the call returns False. Callers that run this in a thread
    and then delete ``local_dir`` must set it first.

    Returns:
        True if all uploads successful (or S3 not configured), False if any failed
    """
    if not is_s3_enabled():
        return True  # Not an error, just not configured

    if not os.path.exists(local_dir):
        return True

    uploads = []
    for root, dirs, files in os.walk(local_dir):
        for filename in files:
            local_path = os.path.join(root, filename)
            rel_path = os.path.relpath(local_path, local_dir)
            uploads.append((f"{s3_prefix}/{rel_path}".replace('\\', '/'), local_path))

    if not uploads:
        return True

    from concurrent.futures import ThreadPoolExecutor

    def _upload(args) -> bool:
        if stop is not None and stop.is_set():
            return False
        return upload_file_to_s3(*args)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return all(list(pool.map(_upload, uploads)))


def rewrite_sqlite_db_paths(content, old_activity_uuid: str, new_activity_key: str):
    """Point code blocks' ``sqliteDbPath`` at a copied activity's own files.

    A code block stores the full storage key of its SQLite database
    (``orgs/{org}/courses/{course}/activities/{activity}/...``). When the
    activity is cloned or imported its files move under ``new_activity_key``
    (``orgs/{org}/courses/{course}/activities/{activity}``), so a key under
    ``old_activity_uuid`` is re-rooted there. Other values are left alone.
    Returns a new structure; ``content`` is not modified.
    """
    if isinstance(content, list):
        return [rewrite_sqlite_db_paths(item, old_activity_uuid, new_activity_key) for item in content]
    if not isinstance(content, dict):
        return content
    rewritten = {
        k: rewrite_sqlite_db_paths(v, old_activity_uuid, new_activity_key)
        for k, v in content.items()
    }
    path = content.get("sqliteDbPath")
    if isinstance(path, str):
        parts = path.split("/")
        if (
            len(parts) > 6
            and parts[0] == "orgs"
            and parts[2] == "courses"
            and parts[4] == "activities"
            and parts[5] == old_activity_uuid
        ):
            rewritten["sqliteDbPath"] = "/".join([new_activity_key, *parts[6:]])
    return rewritten
