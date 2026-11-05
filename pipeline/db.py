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
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    except Exception:
        pass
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
                cadence_per_day INTEGER DEFAULT 0,
                sort_preference TEXT DEFAULT 'recent',
                playlist_group TEXT DEFAULT '',
                enabled INTEGER DEFAULT 1,
                last_checked_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migration for existing monitored_sources
        existing_source_cols = [r[1] for r in cursor.execute("PRAGMA table_info(monitored_sources)").fetchall()]
        if "cadence_per_day" not in existing_source_cols:
            cursor.execute("ALTER TABLE monitored_sources ADD COLUMN cadence_per_day INTEGER DEFAULT 0")
        if "sort_preference" not in existing_source_cols:
            cursor.execute("ALTER TABLE monitored_sources ADD COLUMN sort_preference TEXT DEFAULT 'recent'")
        if "playlist_group" not in existing_source_cols:
            cursor.execute("ALTER TABLE monitored_sources ADD COLUMN playlist_group TEXT DEFAULT ''")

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
                thumbnail TEXT,
                episode INTEGER DEFAULT 0,
                series_name TEXT,
                view_count INTEGER DEFAULT 0,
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

        # Migration for existing processed_posts
        existing_post_cols = [r[1] for r in cursor.execute("PRAGMA table_info(processed_posts)").fetchall()]
        if "thumbnail" not in existing_post_cols:
            cursor.execute("ALTER TABLE processed_posts ADD COLUMN thumbnail TEXT")
        if "episode" not in existing_post_cols:
            cursor.execute("ALTER TABLE processed_posts ADD COLUMN episode INTEGER DEFAULT 0")
        if "series_name" not in existing_post_cols:
            cursor.execute("ALTER TABLE processed_posts ADD COLUMN series_name TEXT")
        if "view_count" not in existing_post_cols:
            cursor.execute("ALTER TABLE processed_posts ADD COLUMN view_count INTEGER DEFAULT 0")

        # 3. Scheduled Cadence Queue
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER,
                source_url TEXT NOT NULL,
                video_id TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT 'youtube',
                title TEXT,
                thumbnail TEXT,
                uploader TEXT,
                episode INTEGER DEFAULT 0,
                series_name TEXT,
                mode TEXT DEFAULT 'approval',
                preset TEXT DEFAULT 'quick_transform',
                status TEXT DEFAULT 'pending',
                scheduled_for TIMESTAMP NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 4. Settings Key-Value Store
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
            "notification_chat_id": getattr(config, "TELEGRAM_CHAT_ID", ""),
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
        val = row["value"] if row else default
        if key == "notification_chat_id" and (not val):
            return getattr(config, "TELEGRAM_CHAT_ID", default or "")
        return val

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

def add_source(platform: str, handle_or_url: str, name: str = None, preset: str = "quick_transform", mode_override: str = None, cadence_per_day: int = 0, sort_preference: str = "recent", playlist_group: str = "") -> int:
    plat, target_url = normalize_platform_url(platform, handle_or_url)
    display_name = name or handle_or_url.strip()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO monitored_sources (platform, handle_or_url, target_url, name, preset, mode_override, cadence_per_day, sort_preference, playlist_group, enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """, (plat, handle_or_url.strip(), target_url, display_name, preset, mode_override, cadence_per_day, sort_preference, playlist_group))
        conn.commit()
        return cursor.lastrowid

def update_source_cadence(source_id: int, cadence_per_day: int, sort_preference: str = None, playlist_group: str = None) -> bool:
    with get_connection() as conn:
        updates = ["cadence_per_day = ?"]
        params = [cadence_per_day]
        if sort_preference is not None:
            updates.append("sort_preference = ?")
            params.append(sort_preference)
        if playlist_group is not None:
            updates.append("playlist_group = ?")
            params.append(playlist_group)
        params.append(source_id)
        cursor = conn.execute(f"UPDATE monitored_sources SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
        return cursor.rowcount > 0

def update_source_mode(source_id: int, mode_override: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("UPDATE monitored_sources SET mode_override = ? WHERE id = ?", (mode_override, source_id))
        conn.commit()
        return cursor.rowcount > 0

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

def record_post(source_id: int, platform: str, video_id: str, source_url: str, title: str, uploader: str, job_dir: str = None, thumbnail: str = None, episode: int = 0, series_name: str = None, view_count: int = 0) -> int:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO processed_posts (source_id, platform, video_id, source_url, title, uploader, job_dir, thumbnail, episode, series_name, view_count, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'detected')
        """, (source_id, platform, str(video_id), source_url, title, uploader, str(job_dir or ""), thumbnail, episode, series_name, view_count))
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

# ==================== Scheduled Queue Helpers ====================

def add_to_scheduled_queue(
    source_id: int,
    source_url: str,
    video_id: str,
    platform: str = "youtube",
    title: str = "",
    thumbnail: str = "",
    uploader: str = "",
    episode: int = 0,
    series_name: str = "",
    mode: str = "approval",
    preset: str = "quick_transform",
    scheduled_for: str = None
) -> int:
    """Queues a catalog video for future drip processing."""
    with get_connection() as conn:
        sched_time = scheduled_for or datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO scheduled_queue (
                source_id, source_url, video_id, platform, title, thumbnail,
                uploader, episode, series_name, mode, preset, status, scheduled_for
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """, (
            source_id, source_url, str(video_id), platform, title, thumbnail,
            uploader, episode, series_name, mode, preset, sched_time
        ))
        conn.commit()
        return cursor.lastrowid

def get_due_scheduled_items() -> list[dict]:
    """Retrieves all scheduled queue items that are due for processing."""
    with get_connection() as conn:
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        rows = conn.execute(
            "SELECT * FROM scheduled_queue WHERE status = 'pending' AND scheduled_for <= ? ORDER BY scheduled_for ASC",
            (now,)
        ).fetchall()
        return [dict(r) for r in rows]

def update_scheduled_item(queue_id: int, status: str):
    with get_connection() as conn:
        conn.execute("UPDATE scheduled_queue SET status = ? WHERE id = ?", (status, queue_id))
        conn.commit()

def get_scheduled_queue(source_id: int = None, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        query = "SELECT * FROM scheduled_queue"
        params = []
        if source_id:
            query += " WHERE source_id = ?"
            params.append(source_id)
        query += " ORDER BY scheduled_for ASC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

def delete_scheduled_item(queue_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM scheduled_queue WHERE id = ?", (queue_id,))
        conn.commit()
        return cursor.rowcount > 0

# Initialize schema automatically when imported
init_db()

