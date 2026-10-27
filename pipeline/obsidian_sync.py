"""Obsidian Content Vault Integration for Shorts Studio Pro.
Saves generated video scripts, metadata, and publication logs directly into markdown notes.
Manages the complete lifecycle: Ideas -> Queue -> Published / Discarded.
"""
import os
import re
import time
import logging
from pathlib import Path
from datetime import datetime
import config

logger = logging.getLogger(__name__)

def get_vault_dirs() -> dict[str, Path]:
    """Ensures structured subdirectories exist within the Obsidian Vault."""
    vault = config.OBSIDIAN_VAULT_DIR
    dirs = {
        "root": vault,
        "published": vault / "Published",
        "queue": vault / "Queue",
        "ideas": vault / "Ideas",
        "discarded": vault / "Discarded"
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs

def sanitize_filename(title: str) -> str:
    """Creates a filesystem-safe filename for Markdown notes."""
    clean = re.sub(r'[\\/*?:"<>|#]', "", str(title)).strip()
    clean = re.sub(r'\s+', " ", clean)
    return clean[:60] if clean else "Untitled_Short"

def build_note_filename(title: str, identifier: str = None) -> str:
    """Creates a collision-free filename with optional job or post ID."""
    safe_title = sanitize_filename(title)
    today_str = datetime.now().strftime("%Y-%m-%d")
    if identifier:
        clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(identifier))
        return f"{today_str} - {safe_title} [{clean_id}].md"
    return f"{today_str} - {safe_title}.md"

def format_tags_yaml(tags) -> str:
    """Formats tags cleanly for YAML frontmatter."""
    if isinstance(tags, str):
        raw_list = [t.strip() for t in tags.replace(',', ' ').split() if t.strip()]
    elif isinstance(tags, (list, tuple, set)):
        raw_list = [str(t).strip() for t in tags if str(t).strip()]
    else:
        raw_list = ["Shorts", "Viral"]

    clean = [t.lstrip('#') for t in raw_list if t.lstrip('#')][:12]
    if not clean:
        clean = ["Shorts", "Viral"]
    return "\n".join(f"  - {t}" for t in clean)

def save_short_to_obsidian(video_meta: dict, status: str = "queued", identifier: str = None) -> Path:
    """
    Writes a structured, aesthetically pleasing Markdown note for Obsidian.
    Includes YAML frontmatter, media badges, full spoken script, and YouTube metadata.
    """
    dirs = get_vault_dirs()
    if status == "published":
        target_dir = dirs["published"]
    elif status == "discarded":
        target_dir = dirs["discarded"]
    elif status == "idea":
        target_dir = dirs["ideas"]
    else:
        target_dir = dirs["queue"]
    
    title = video_meta.get("title") or video_meta.get("seo_title") or "Viral Short"
    safe_title = sanitize_filename(title)
    today_str = datetime.now().strftime("%Y-%m-%d")
    timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    note_id = str(identifier or video_meta.get("id") or video_meta.get("job_id") or "")
    filename = build_note_filename(title, identifier=note_id if note_id else None)
    file_path = target_dir / filename

    youtube_url = video_meta.get("youtube_url", "")
    source_url = video_meta.get("source_url", "")
    topic_title = video_meta.get("topic_title") or video_meta.get("movie_title") or "Trending"
    music_track = video_meta.get("music_track") or "Original Sound"
    narration = video_meta.get("narration") or ""
    description = video_meta.get("description") or video_meta.get("seo_desc") or ""
    raw_tags = video_meta.get("hashtags") or video_meta.get("seo_tags") or ["Shorts", "Viral"]

    if isinstance(raw_tags, str):
        tags_list = [t.strip().lstrip('#') for t in raw_tags.replace(',', ' ').split() if t.strip()]
    elif isinstance(raw_tags, (list, tuple)):
        tags_list = [str(t).strip().lstrip('#') for t in raw_tags if str(t).strip()]
    else:
        tags_list = ["Shorts", "Viral"]

    clean_tags_str = ' '.join(f"#{t}" for t in tags_list[:12])

    yt_badge = f"[▶️ Watch on YouTube]({youtube_url})" if youtube_url else "⏳ *Pending Publication*"
    source_badge = f"[🔗 Original Source]({source_url})" if source_url else "Direct Upload"

    content = f"""---
id: "{note_id}"
title: "{title.replace('"', '')}"
date: {today_str}
timestamp: "{timestamp_str}"
status: "{status}"
topic: "{str(topic_title).replace('"', '')}"
music: "{str(music_track).replace('"', '')}"
youtube_url: "{youtube_url}"
source_url: "{source_url}"
tags:
{format_tags_yaml(tags_list)}
---

# 🎬 {title}

> {yt_badge} • {source_badge} • **Status**: `{status.upper()}`

---

## 📌 Video Overview
- **Identifier**: `{note_id or 'N/A'}`
- **Topic / Movie**: `{topic_title}`
- **Music Track**: `{music_track}`
- **Date Processed**: `{timestamp_str}`
- **Format**: `9:16 Vertical Short`

---

## 🎙️ Spoken Narration Script
{narration if narration else "*(Visual Retouch / Quick Transform - No AI Spoken Script)*"}

---

## 📝 YouTube Description & Hashtags
```text
{description}
```

### Viral Hashtags
{clean_tags_str}

---
*Auto-managed by Shorts Studio Pro Vault Lifecycle*
"""

    try:
        file_path.write_text(content, encoding="utf-8")
        logger.info(f"Saved Obsidian note: {file_path}")
        update_vault_dashboard()
        return file_path
    except Exception as e:
        logger.warning(f"Could not write note to Obsidian Vault: {e}")
        return file_path

def find_note_in_dir(directory: Path, identifier: str = None, title: str = None) -> Path | None:
    """Finds an existing markdown note by identifier in filename/frontmatter, or fallback title."""
    if not directory.exists():
        return None

    clean_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(identifier)) if identifier else ""

    # 1. Check exact or ID-tagged filenames
    for file in directory.glob("*.md"):
        if clean_id and f"[{clean_id}]" in file.name:
            return file
    
    # 2. Check note content / frontmatter for exact ID
    if clean_id:
        for file in directory.glob("*.md"):
            try:
                head = file.read_text(encoding="utf-8", errors="ignore")[:600]
                if f'id: "{clean_id}"' in head or f'id: {clean_id}' in head:
                    return file
            except Exception:
                pass

    # 3. Fallback match by sanitized title
    if title:
        safe_title = sanitize_filename(title)
        for file in directory.glob("*.md"):
            if safe_title.lower() in file.stem.lower():
                return file

    return None

def promote_short_to_published(identifier: str = None, title: str = None, video_meta: dict = None) -> Path:
    """
    Transitions a short note from Queue to Published:
    - Moves note from Queue/ to Published/
    - Updates YAML frontmatter with status='published' and the live youtube_url
    - Updates Dashboard.md
    """
    dirs = get_vault_dirs()
    meta = video_meta or {}
    meta_title = meta.get("title") or title or "Viral Short"
    youtube_url = meta.get("youtube_url", "")
    
    existing_file = find_note_in_dir(dirs["queue"], identifier=identifier, title=meta_title)
    
    if existing_file and existing_file.exists():
        try:
            content = existing_file.read_text(encoding="utf-8")
            
            # Update status in frontmatter
            content = re.sub(r'status:\s*["\']?[a-zA-Z0-9_-]+["\']?', 'status: "published"', content)
            
            # Update YouTube URL
            if youtube_url:
                content = re.sub(r'youtube_url:\s*["\']?.*?["\']?(\r?\n)', f'youtube_url: "{youtube_url}"\\1', content)
                content = re.sub(r'⏳\s*\*Pending Publication\*', f'[▶️ Watch on YouTube]({youtube_url})', content)
            
            # Update status badge in body
            content = re.sub(r'\*\*Status\*\*:\s*`[A-Z0-9_-]+`', '**Status**: `PUBLISHED`', content)
            
            new_file_path = dirs["published"] / existing_file.name
            new_file_path.write_text(content, encoding="utf-8")
            
            # Unlink from queue
            existing_file.unlink(missing_ok=True)
            logger.info(f"Promoted Obsidian note from Queue to Published: {new_file_path}")
            update_vault_dashboard()
            return new_file_path
        except Exception as e:
            logger.warning(f"Error moving note from Queue to Published: {e}")

    # Fallback: create fresh note in Published
    meta["youtube_url"] = youtube_url
    meta["title"] = meta_title
    return save_short_to_obsidian(meta, status="published", identifier=identifier)

def discard_short_note(identifier: str = None, title: str = None) -> bool:
    """Moves a note from Queue to Discarded and marks status as discarded."""
    dirs = get_vault_dirs()
    existing_file = find_note_in_dir(dirs["queue"], identifier=identifier, title=title)
    
    if existing_file and existing_file.exists():
        try:
            content = existing_file.read_text(encoding="utf-8")
            content = re.sub(r'status:\s*["\']?[a-zA-Z0-9_-]+["\']?', 'status: "discarded"', content)
            content = re.sub(r'\*\*Status\*\*:\s*`[A-Z0-9_-]+`', '**Status**: `DISCARDED`', content)
            
            dest = dirs["discarded"] / existing_file.name
            dest.write_text(content, encoding="utf-8")
            existing_file.unlink(missing_ok=True)
            logger.info(f"Archived discarded Obsidian note: {dest}")
            update_vault_dashboard()
            return True
        except Exception as e:
            logger.warning(f"Error discarding Obsidian note: {e}")
            return False
            
    return False

def scan_ideas_vault() -> list[dict]:
    """
    Bi-directional sync: Scans yt_shorts_vault/Ideas/ for user-dropped notes.
    Looks for notes tagged `#ready` or with frontmatter `status: ready` or `status: queue`
    and extracts the video link, preset, and instructions.
    """
    dirs = get_vault_dirs()
    ready_ideas = []

    for file in sorted(dirs["ideas"].glob("*.md")):
        try:
            raw = file.read_text(encoding="utf-8")
            # Frontmatter check
            status_match = re.search(r'status:\s*["\']?(ready|queue|queued)["\']?', raw, re.I)
            has_ready_tag = "#ready" in raw.lower() or "#queue" in raw.lower()
            
            if not (status_match or has_ready_tag):
                continue
                
            # Extract video URL
            url_match = re.search(r'(?:url|source_url|link):\s*["\']?(https?://[^\s"\'>]+)["\']?', raw, re.I)
            if not url_match:
                # Search raw text for first http/https link
                raw_url_match = re.search(r'(https?://[^\s)\]]+)', raw)
                url = raw_url_match.group(1) if raw_url_match else ""
            else:
                url = url_match.group(1)
                
            if not url:
                continue

            preset_match = re.search(r'preset:\s*["\']?([a-zA-Z0-9_-]+)["\']?', raw, re.I)
            preset = preset_match.group(1) if preset_match else "gist"

            note_match = re.search(r'note:\s*["\']?([^"\n\r]+)["\']?', raw, re.I)
            note = note_match.group(1).strip() if note_match else ""

            ready_ideas.append({
                "file_path": file,
                "title": file.stem,
                "url": url,
                "preset": preset,
                "note": note
            })
        except Exception as err:
            logger.warning(f"Error reading idea note {file.name}: {err}")

    return ready_ideas

def mark_idea_processed(idea_path: Path, job_id: str):
    """Updates an idea note after being dispatched into the pipeline."""
    try:
        if not idea_path.exists():
            return
        content = idea_path.read_text(encoding="utf-8")
        timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        content = re.sub(r'status:\s*["\']?(ready|queue|queued)["\']?', f'status: "processing"', content, flags=re.I)
        if "#ready" in content:
            content = content.replace("#ready", "#processing")
        if "#queue" in content:
            content = content.replace("#queue", "#processing")
            
        content += f"\n\n---\n*Dispatched into pipeline job `{job_id}` at {timestamp_str}*\n"
        idea_path.write_text(content, encoding="utf-8")
        update_vault_dashboard()
    except Exception as e:
        logger.warning(f"Error marking idea as processed: {e}")

def update_vault_dashboard():
    """Generates an interactive, comprehensive Dashboard.md at the root of the Obsidian Vault."""
    dirs = get_vault_dirs()
    dashboard_path = dirs["root"] / "Dashboard.md"

    published_files = list(dirs["published"].glob("*.md"))
    queue_files = list(dirs["queue"].glob("*.md"))
    idea_files = list(dirs["ideas"].glob("*.md"))
    discarded_files = list(dirs["discarded"].glob("*.md"))

    recent_published = sorted(published_files, key=lambda f: f.stat().st_mtime, reverse=True)[:10]
    recent_queue = sorted(queue_files, key=lambda f: f.stat().st_mtime, reverse=True)[:10]
    recent_ideas = sorted(idea_files, key=lambda f: f.stat().st_mtime, reverse=True)[:10]

    pub_links = "\n".join([f"- [[Published/{f.name}|{f.stem}]]" for f in recent_published]) or "- *No published videos yet*"
    queue_links = "\n".join([f"- [[Queue/{f.name}|{f.stem}]]" for f in recent_queue]) or "- *No videos currently in queue*"
    idea_links = "\n".join([f"- [[Ideas/{f.name}|{f.stem}]]" for f in recent_ideas]) or "- *No pending ideas. Create notes here with URLs to auto-queue!*"

    content = f"""# 🚀 Shorts Studio Pro - Content Vault Dashboard

Welcome to your central YouTube Shorts library, idea bank, and editorial calendar.

---

## 📊 Performance & Inventory
| Category | Note Count | Description |
| :--- | :--- | :--- |
| **🎉 Published Shorts** | `{len(published_files)}` | Live YouTube Shorts with full metadata & URLs |
| **⏳ In Review / Queue** | `{len(queue_files)}` | Rendered videos awaiting review or upload |
| **💡 Content Ideas** | `{len(idea_files)}` | Concept notes & links waiting to be produced |
| **📁 Total Managed Notes** | `{len(published_files) + len(queue_files) + len(idea_files)}` | Active library total (Archive: `{len(discarded_files)}`) |

---

## 🕒 Ready / Pending Review Queue
{queue_links}

---

## 💡 Content Ideas Bank
> *Tip: Add video URLs with `status: ready` or tag `#ready` in your Idea notes to auto-produce them!*
{idea_links}

---

## 🌟 Recently Published Shorts
{pub_links}

---
*Last synced: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}*
"""

    try:
        dashboard_path.write_text(content, encoding="utf-8")
    except Exception as e:
        logger.warning(f"Could not update Dashboard.md: {e}")
