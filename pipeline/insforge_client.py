"""InsForge Cloud Backend & Storage Integration for Shorts Studio Pro.
Provides persistent PostgreSQL storage and S3-compatible media offloading.
"""
import os
import shutil
import logging
import subprocess
import asyncio
from pathlib import Path
import config

logger = logging.getLogger(__name__)

def is_configured() -> bool:
    """Returns True if InsForge project credentials are configured."""
    return bool(config.INSFORGE_PROJECT_ID and (config.INSFORGE_API_KEY or (config.BASE_DIR / ".insforge" / "project.json").exists()))

def get_public_url(key: str, bucket: str = None) -> str:
    """Constructs the public CDN URL for an object stored in InsForge."""
    b = bucket or config.INSFORGE_STORAGE_BUCKET
    base = config.INSFORGE_HOST.rstrip("/")
    return f"{base}/storage/v1/object/public/{b}/{key}"

def upload_file(local_path: Path, key: str = None, bucket: str = None) -> str | None:
    """
    Uploads a video or media file to InsForge Object Storage using the InsForge CLI.
    Returns the public URL of the uploaded object, or None if failed.
    """
    if not is_configured() or not local_path.exists():
        return None

    b = bucket or config.INSFORGE_STORAGE_BUCKET
    object_key = key or local_path.name

    cmd = [
        "npx", "@insforge/cli", "storage", "upload",
        str(local_path),
        "--bucket", b,
        "--key", object_key
    ]

    try:
        # Use shell=True on Windows for npx resolution
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120, shell=(os.name == 'nt'))
        if res.returncode == 0:
            url = get_public_url(object_key, bucket=b)
            logger.info(f"☁️ Uploaded {local_path.name} to InsForge Storage: {url}")
            return url
        else:
            logger.warning(f"InsForge upload notice: {res.stderr[:200]}")
            return None
    except Exception as e:
        logger.error(f"Failed to upload to InsForge: {e}")
        return None

async def upload_file_async(local_path: Path, key: str = None, bucket: str = None) -> str | None:
    """Async wrapper for offloading media upload to a background thread."""
    return await asyncio.to_thread(upload_file, local_path, key, bucket)

def execute_sql(sql_query: str) -> bool:
    """Executes a SQL statement against the remote InsForge PostgreSQL database."""
    if not is_configured():
        return False

    cmd = ["npx", "@insforge/cli", "db", "query", sql_query]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=(os.name == 'nt'))
        return res.returncode == 0
    except Exception as e:
        logger.error(f"Error executing InsForge SQL: {e}")
        return False

