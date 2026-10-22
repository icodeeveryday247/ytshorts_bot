"""SQLite persistence layer for social media monitoring, deduplication, and posting queue."""
import os
import json
import sqlite3
import logging
from pathlib import Path
from datetime import datetime
import config

logger = logging.getLogger(__name__)

DB_PATH = config.BASE_DIR / "monitor.db"

def get_connection(db_path: Path = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn

def init_db(db_path: Path = None):
    """Initializes tables and default settings if they do not exist."""
    path = db_path or DB_PATH
    with get_connection(path) as conn:
        cursor = conn.cursor()
        
        # 1. Monitored Accounts / Channels
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS monitored_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                handle_or_url TEXT NOT NULL,
                target_url TEXT NOT NULL,
                name TEXT,
                preset TEXT DEFAULT 'quick_transform',
                mode_override TEXT,
                enabled INTEGER DEFAULT 1,
                last_checked_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. Processed & Pending Videos
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS processed_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER,
                platform TEXT NOT NULL,
                video_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                title TEXT,
                uploader TEXT,
                status TEXT DEFAULT 'detected',
                job_dir TEXT,
                rendered_video_path TEXT,
                seo_title TEXT,
                seo_desc TEXT,
                seo_tags TEXT,
                youtube_video_id TEXT,
                youtube_url TEXT,
                error_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(platform, video_id)
            )
        """)

        # 3. Settings Key-Value Store
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        # Seed default settings
        defaults = {
            "global_mode": "approval",          # "approval" (Mode A) or "autopilot" (Mode B)
            "youtube_privacy": config.YOUTUBE_PRIVACY or "private",
            "check_interval_minutes": "15",
            "notification_chat_id": "",
            "default_preset": "quick_transform"
        }
        for k, v in defaults.items():
            cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))

        conn.commit()
        logger.info(f"Database initialized at {path}")

# ==================== Settings Helpers ====================

def get_setting(key: str, default: str = None) -> str:
    with get_connection() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

def set_setting(key: str, value: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value))
        )
        conn.commit()

def get_all_settings() -> dict:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}

# ==================== Sources Helpers ====================

def normalize_platform_url(platform: str, handle_or_url: str) -> tuple[str, str]:
    """Normalizes social media handles or URLs into clean target URLs and detected platform."""
    s = handle_or_url.strip()
    plat = platform.lower().strip() if platform else ""
    
    # Auto-detect platform if omitted or generic
    if not plat or plat == "auto":
        lower_s = s.lower()
        if "tiktok.com" in lower_s:
            plat = "tiktok"
        elif "instagram.com" in lower_s:
            plat = "instagram"
        elif "twitter.com" in lower_s or "x.com" in lower_s:
            plat = "twitter"
        elif "youtube.com" in lower_s or "youtu.be" in lower_s:
            plat = "youtube"
        elif "facebook.com" in lower_s or "fb.watch" in lower_s:
            plat = "facebook"
        else:
            plat = "other"

    if s.startswith("http://") or s.startswith("https://"):
        return plat, s

    # Handle handle syntax (@username)
    clean_handle = s.lstrip("@").strip()
    if plat == "tiktok":
        return plat, f"https://www.tiktok.com/@{clean_handle}"
    elif plat == "instagram":
        return plat, f"https://www.instagram.com/{clean_handle}/"
    elif plat == "twitter":
        return plat, f"https://x.com/{clean_handle}"
    elif plat == "youtube":
        return plat, f"https://www.youtube.com/@{clean_handle}/shorts"
    elif plat == "facebook":
        return plat, f"https://www.facebook.com/{clean_handle}/videos"
    else:
        return plat, s

def add_source(platform: str, handle_or_url: str, name: str = None, preset: str = "quick_transform", mode_override: str = None) -> int:
    plat, target_url = normalize_platform_url(platform, handle_or_url)
    display_name = name or handle_or_url.strip()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO monitored_sources (platform, handle_or_url, target_url, name, preset, mode_override, enabled)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (plat, handle_or_url.strip(), target_url, display_name, preset, mode_override))
        conn.commit()
        return cursor.lastrowid

def list_sources(enabled_only: bool = False) -> list[dict]:
    with get_connection() as conn:
        query = "SELECT * FROM monitored_sources"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY id DESC"
        rows = conn.execute(query).fetchall()
        return [dict(r) for r in rows]

def get_source(source_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM monitored_sources WHERE id = ?", (source_id,)).fetchone()
        return dict(row) if row else None

def delete_source(source_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM monitored_sources WHERE id = ?", (source_id,))
        conn.commit()
        return cursor.rowcount > 0

def toggle_source(source_id: int, enabled: bool = None) -> bool:
    with get_connection() as conn:
        if enabled is None:
            conn.execute("UPDATE monitored_sources SET enabled = CASE WHEN enabled = 1 THEN 0 ELSE 1 END WHERE id = ?", (source_id,))
        else:
            conn.execute("UPDATE monitored_sources SET enabled = ? WHERE id = ?", (1 if enabled else 0, source_id))
        conn.commit()
        return True

def update_source_last_checked(source_id: int):
    with get_connection() as conn:
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE monitored_sources SET last_checked_at = ? WHERE id = ?", (now, source_id))
        conn.commit()

# ==================== Processed Posts Helpers ====================

def is_post_processed(platform: str, video_id: str) -> bool:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id FROM processed_posts WHERE platform = ? AND video_id = ?",
            (platform, str(video_id))
        ).fetchone()
        return row is not None

def record_post(source_id: int, platform: str, video_id: str, source_url: str, title: str, uploader: str, job_dir: str = None) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO processed_posts (source_id, platform, video_id, source_url, title, uploader, job_dir, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'detected')
        """, (source_id, platform, str(video_id), source_url, title, uploader, str(job_dir or "")))
        conn.commit()
        if cursor.lastrowid:
            return cursor.lastrowid
        # If already exists, return existing id
        row = conn.execute("SELECT id FROM processed_posts WHERE platform = ? AND video_id = ?", (platform, str(video_id))).fetchone()
        return row["id"] if row else 0

def update_post(post_id: int, **kwargs):
    if not kwargs:
        return
    kwargs["updated_at"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    fields = []
    values = []
    for k, v in kwargs.items():
        fields.append(f"{k} = ?")
        if isinstance(v, (list, dict)):
            values.append(json.dumps(v))
        else:
            values.append(v)
    values.append(post_id)

    with get_connection() as conn:
        query = f"UPDATE processed_posts SET {', '.join(fields)} WHERE id = ?"
        conn.execute(query, values)
        conn.commit()

def get_post(post_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM processed_posts WHERE id = ?", (post_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        if d.get("seo_tags"):
            try:
                d["seo_tags"] = json.loads(d["seo_tags"])
            except Exception:
                pass
        return d

def get_pending_posts() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM processed_posts WHERE status = 'pending_approval' ORDER BY id DESC"
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            if d.get("seo_tags"):
                try:
                    d["seo_tags"] = json.loads(d["seo_tags"])
                except Exception:
                    pass
            result.append(d)
        return result

def get_recent_posts(limit: int = 30) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM processed_posts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

# Initialize schema automatically when imported
init_db()
