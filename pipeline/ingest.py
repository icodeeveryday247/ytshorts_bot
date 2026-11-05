import os
import re
import html
import json
import time
import logging
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
import yt_dlp
from yt_dlp.utils import download_range_func
import config

logger = logging.getLogger(__name__)

YT_CC = "Creative Commons Attribution license (reuse allowed)"
ARCHIVE_OK = [
    (r"creativecommons\.org/publicdomain/(zero|mark)", "Public Domain / CC0"),
    (r"creativecommons\.org/licenses/by/", "CC BY"),
    (r"creativecommons\.org/licenses/by-sa/", "CC BY-SA"),
]
UA_STR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
UA = {"User-Agent": UA_STR}

@dataclass
class SourceInfo:
    ok: bool
    reason: str = ""
    license: str = "Standard Social"
    title: str = ""
    creator: str = ""
    url: str = ""
    download_url: str = ""
    duration: float | None = None
    is_licensed_source: bool = False
    track: str = ""
    artist: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)

    @property
    def attribution(self) -> str:
        if not self.url:
            return ""
        by = f" by {self.creator}" if self.creator else ""
        return f'Source: "{self.title}"{by} ({self.license}) {self.url}'

    @classmethod
    def owned(cls, title: str) -> "SourceInfo":
        return cls(
            ok=True,
            license="User-Attested / Owned Rights",
            title=title or "Uploaded Clip",
            is_licensed_source=True
        )


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _strip(s: str) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape(s or "")).strip()


def resolve_url(url: str) -> str:
    """Expands shortened URLs (vt.tiktok.com, vm.tiktok.com, t.co, bit.ly)."""
    if any(domain in url for domain in ["vt.tiktok.com", "vm.tiktok.com", "t.co", "bit.ly"]):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.geturl()
        except Exception as e:
            logger.warning(f"Could not resolve redirect for {url}: {e}")
    return url


def probe_source(url: str) -> SourceInfo:
    """Probes video URL for metadata, duration, music tracks, and open licensing."""
    canonical_url = resolve_url(url)
    host = urllib.parse.urlparse(canonical_url).netloc.lower().removeprefix("www.")
    
    try:
        # 1. Archive.org probe
        if host == "archive.org":
            ident = re.search(r"/details/([^/?#]+)", canonical_url)
            if not ident:
                return SourceInfo(False, "Send an archive.org /details/ link.")
            md = _get_json(f"https://archive.org/metadata/{ident.group(1)}").get("metadata", {})
            lic_url = md.get("licenseurl", "")
            label = next((lbl for pat, lbl in ARCHIVE_OK if re.search(pat, lic_url)), None)
            if not label:
                label = "Internet Archive (Standard)"
            creator = md.get("creator", "")
            creator = ", ".join(creator) if isinstance(creator, list) else creator
            return SourceInfo(
                ok=True,
                license=label,
                title=md.get("title", "Archive Clip"),
                creator=creator,
                url=canonical_url,
                description=md.get("description", ""),
                is_licensed_source=bool(label in ["Public Domain / CC0", "CC BY", "CC BY-SA"])
            )

        # 2. Wikimedia Commons probe
        if host == "commons.wikimedia.org":
            name = urllib.parse.unquote(urllib.parse.urlparse(canonical_url).path.split("/wiki/", 1)[-1])
            q = urllib.parse.urlencode({
                "action": "query", "titles": name, "prop": "imageinfo",
                "iiprop": "extmetadata|url", "format": "json"
            })
            page = next(iter(_get_json(f"https://commons.wikimedia.org/w/api.php?{q}")["query"]["pages"].values()))
            ii = page["imageinfo"][0]
            ext = ii["extmetadata"]
            lic = _strip(ext.get("LicenseShortName", {}).get("value", ""))
            return SourceInfo(
                ok=True,
                license=lic or "CC / Public Domain",
                title=name.removeprefix("File:"),
                creator=_strip(ext.get("Artist", {}).get("value", "")),
                url=canonical_url,
                download_url=ii["url"],
                is_licensed_source=True
            )

        # 3. YouTube & General Social Media (TikTok, Reels, Twitter) via yt-dlp
        ydl_opts = {
            'quiet': True,
            'skip_download': True,
            'noplaylist': True,
            'http_headers': UA
        }
        # Attach browser session cookies for platforms that require auth (TikTok, Twitter/X)
        if config.COOKIES_FILE.exists():
            ydl_opts['cookiefile'] = str(config.COOKIES_FILE)
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            meta = ydl.extract_info(canonical_url, download=False)
            dur = meta.get("duration") or 0.0
            lic = meta.get("license") or "Standard License"
            is_cc = lic == YT_CC

            track = meta.get("track") or meta.get("alt_title") or ""
            artist = meta.get("artist") or meta.get("creator") or ""
            desc = meta.get("description") or ""
            tags = meta.get("tags") or []

            return SourceInfo(
                ok=True,
                license="CC BY" if is_cc else "Social / Fair Use",
                title=meta.get("title", "Social Video"),
                creator=meta.get("uploader", "Unknown"),
                url=canonical_url,
                duration=dur,
                is_licensed_source=is_cc,
                track=track,
                artist=artist,
                description=desc[:500],
                tags=tags[:10]
            )

    except Exception as e:
        logger.error(f"Error probing source {canonical_url}: {e}")
        err_str = str(e)
        if "blocked from accessing" in err_str.lower() or "ip address is blocked" in err_str.lower() or "bot" in err_str.lower():
            logger.warning(f"Cloud IP block detected probing {canonical_url}. Activating graceful fallback.")
            creator = "Social Creator"
            m_user = re.search(r"@([a-zA-Z0-9_.-]+)", canonical_url)
            if m_user:
                creator = f"@{m_user.group(1)}"
            return SourceInfo(
                ok=True,
                license="Social / Fair Use",
                title=f"Social Clip ({creator})",
                creator=creator,
                url=canonical_url,
                duration=60.0,
                is_licensed_source=False,
                description="Notice: Stream metadata inspected via graceful fallback. Cloud host IP is restricted by platform anti-bot; if download fails, upload your cookies.txt in the WebApp."
            )
        return SourceInfo(False, f"Could not inspect video stream ({e})")


import shutil
import subprocess

class YtDlpLogger:
    """Streams yt-dlp log and progress events to standard logging and real-time job logs."""
    def __init__(self, log_fn=None):
        self.log_fn = log_fn

    def debug(self, msg: str):
        if "[download]" in msg and "%" in msg:
            if self.log_fn:
                self.log_fn(msg.strip())
        logger.debug(f"[yt-dlp] {msg}")

    def info(self, msg: str):
        logger.info(f"[yt-dlp] {msg}")
        if self.log_fn and not ("[download]" in msg and "%" in msg):
            self.log_fn(msg.strip())

    def warning(self, msg: str):
        logger.warning(f"[yt-dlp] {msg}")
        if self.log_fn:
            self.log_fn(f"⚠️ {msg.strip()}")

    def error(self, msg: str):
        logger.error(f"[yt-dlp] {msg}")
        if self.log_fn:
            self.log_fn(f"❌ {msg.strip()}")

def download_via_cobalt(url: str, out_raw_path: Path, log_fn=None) -> tuple[bool, dict]:
    """
    Attempts to download video stream using Cobalt Turbo API with high-speed direct CDN streaming.
    Returns (success: bool, meta: dict).
    """
    import urllib.request
    import json

    instances = []
    if config.COBALT_API_URL:
        instances.append(config.COBALT_API_URL)
    instances.extend(config.COBALT_INSTANCES)

    if not instances:
        return False, {}

    for instance in instances:
        instance_url = instance.rstrip("/") + "/"
        try:
            if log_fn:
                log_fn(f"⚡ Testing Cobalt Turbo stream ({instance[:28]})...")
            
            headers = {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": UA_STR
            }
            if config.COBALT_API_KEY:
                headers["Authorization"] = f"Bearer {config.COBALT_API_KEY}"
                headers["Api-Key"] = config.COBALT_API_KEY

            body = json.dumps({
                "url": url,
                "videoQuality": "1080",
                "downloadMode": "auto"
            }).encode("utf-8")

            req = urllib.request.Request(instance_url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=config.COBALT_TIMEOUT) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    stream_url = data.get("url")
                    if not stream_url and data.get("picker"):
                        for item in data.get("picker", []):
                            if item.get("type") == "video" or item.get("url"):
                                stream_url = item.get("url")
                                break

                    if stream_url:
                        if log_fn:
                            log_fn("⚡ Cobalt Turbo stream acquired! Downloading direct MP4...")
                        
                        dl_req = urllib.request.Request(stream_url, headers={"User-Agent": UA_STR})
                        downloaded_bytes = 0
                        with urllib.request.urlopen(dl_req, timeout=35) as dl_resp, open(out_raw_path, "wb") as f:
                            total_size = int(dl_resp.headers.get("content-length", 0))
                            last_log_t = time.time()
                            while True:
                                chunk = dl_resp.read(1024 * 512)
                                if not chunk:
                                    break
                                f.write(chunk)
                                downloaded_bytes += len(chunk)
                                now = time.time()
                                if log_fn and (now - last_log_t >= 1.5):
                                    last_log_t = now
                                    mb = downloaded_bytes / (1024 * 1024)
                                    tot_str = f" / {total_size / (1024*1024):.1f} MB" if total_size > 0 else ""
                                    log_fn(f"⚡ Cobalt Turbo: {mb:.1f} MB{tot_str} streamed...")

                        if out_raw_path.exists() and out_raw_path.stat().st_size > 10000:
                            mb = out_raw_path.stat().st_size / (1024 * 1024)
                            if log_fn:
                                log_fn(f"⚡ Cobalt Turbo download finished ({mb:.1f} MB)!")
                            return True, {
                                "title": data.get("filename") or "Social Video",
                                "description": "",
                                "tags": ["Shorts", "Viral"]
                            }
                elif resp.status in (400, 401, 403):
                    err_data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    err_code = err_data.get("error", {}).get("code", "unknown")
                    logger.warning(f"Cobalt instance {instance} rejected request: {err_code}")
        except Exception as e:
            logger.debug(f"Cobalt instance {instance} skipped: {e}")
            continue

    if log_fn:
        log_fn("ℹ️ Cobalt Turbo unavailable; seamlessly switching to yt-dlp...")
    return False, {}

def download_clip(source_url: str, out_dir: Path, start: int = None, end: int = None, log_fn=None) -> tuple[Path, dict]:
    """
    Downloads clean video stream with robust format fallbacks and fast, reliable FFmpeg slicing.
    Returns (video_path, metadata_dict).
    """
    from pipeline import render

    out_dir.mkdir(parents=True, exist_ok=True)
    canonical_url = resolve_url(source_url)
    
    msg = f"Connecting to video source: {canonical_url[:65]}..."
    logger.info(msg)
    if log_fn:
        log_fn(msg)

    # Temporary raw output template before slicing
    raw_file = out_dir / "raw_source.mp4"
    raw_template = str(out_dir / "raw_source.%(ext)s")
    meta_dict = {}

    # Fast-Path: Attempt Cobalt Turbo first
    range_slicing_active = False
    cobalt_ok, cobalt_meta = download_via_cobalt(canonical_url, raw_file, log_fn=log_fn)
    if cobalt_ok and raw_file.exists() and raw_file.stat().st_size > 10000:
        meta_dict = cobalt_meta
    else:
        # Fallback to hardened yt-dlp extractor
        opts = {
            "outtmpl": raw_template,
            "format": "bestvideo[height<=1080][fps<=30]+bestaudio/best[height<=1080]/best",
            "merge_output_format": "mp4",
            "quiet": False,
            "no_warnings": False,
            "noplaylist": True,
            "socket_timeout": 25,
            "retries": 3,
            "fragment_retries": 3,
            "concurrent_fragment_downloads": 4,
            "buffersize": 1024 * 1024,
            "http_headers": UA,
            "logger": YtDlpLogger(log_fn),
            # Bypass YouTube bot-checks on cloud hosts like Render
            "extractor_args": {
                "youtube": {
                    "player_client": ["android", "ios", "mweb", "web"]
                }
            }
        }

        # Direct HTTP range streaming: download ONLY the requested 15-60s window instead of the full gigabyte file!
        if start is not None and end is not None and end > start:
            try:
                opts["download_ranges"] = download_range_func(None, [(start, end)])
                opts["force_keyframes_at_cuts"] = True
                range_slicing_active = True
                if log_fn:
                    log_fn(f"⚡ Range Turbo Active: Streaming only requested window ({start}s - {end}s)...")
            except Exception as e:
                logger.warning(f"Failed to enable yt-dlp download_ranges: {e}")
                range_slicing_active = False

        # Attach browser session cookies for platforms that require auth (TikTok, Twitter/X)
        if config.COOKIES_FILE.exists():
            opts['cookiefile'] = str(config.COOKIES_FILE)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                if log_fn:
                    log_fn("Extracting stream metadata and downloading formats...")
                info = ydl.extract_info(canonical_url, download=True)
                if info:
                    meta_dict = {
                        "title": info.get("title", ""),
                        "description": (info.get("description") or "")[:400],
                        "track": info.get("track") or "",
                        "artist": info.get("artist") or "",
                        "uploader": info.get("uploader", ""),
                        "tags": info.get("tags") or []
                    }
        except Exception as dl_err:
            err_msg = str(dl_err)
            if "blocked from accessing" in err_msg.lower() or "ip address is blocked" in err_msg.lower():
                if config.COOKIES_FILE.exists():
                    user_msg = (
                        "TikTok returned code 10204 with cookies active. "
                        "This video appears to be deleted, private/friends-only, or region-restricted by the creator. "
                        "Please test with a public, active TikTok video link or use Direct Upload."
                    )
                else:
                    user_msg = (
                        "TikTok blocked Render cloud host IP. "
                        "To download: Upload your session 'cookies.txt' in the WebApp (Cloud Scraper Session Cookies section) "
                        "or download the clip locally and use Direct Upload."
                    )
                if log_fn:
                    log_fn(f"❌ {user_msg}")
                raise RuntimeError(user_msg) from dl_err
            raise

    # Locate downloaded raw file
    found_raw = None
    for p in out_dir.glob("raw_source.*"):
        if p.suffix.lower() in [".mp4", ".mkv", ".mov", ".webm"]:
            found_raw = p
            break

    if not found_raw or not found_raw.exists():
        for p in out_dir.glob("source.*"):
            if p.suffix.lower() in [".mp4", ".mkv", ".mov", ".webm"]:
                found_raw = p
                break
    raw_file = found_raw

    if not raw_file or not raw_file.exists():
        # Fallback check if it was named source directly
        for p in out_dir.glob("source.*"):
            if p.suffix.lower() in [".mp4", ".mkv", ".mov", ".webm"]:
                raw_file = p
                break

    if not raw_file or not raw_file.exists():
        raise FileNotFoundError(f"Video stream could not be downloaded from {canonical_url}")

    file_size_mb = raw_file.stat().st_size / (1024 * 1024)
    size_msg = f"Download complete ({file_size_mb:.1f} MB)"
    logger.info(size_msg)
    if log_fn:
        log_fn(size_msg)

    # Apply fast, reliable FFmpeg slicing if start and end are requested
    if start is not None and end is not None:
        target_clip = out_dir / "source.mp4"

        # If Range Turbo already downloaded the exact slice directly, bypass secondary slicing
        if range_slicing_active and raw_file.exists() and raw_file.stat().st_size > 1000:
            logger.info("Range Turbo already downloaded the precise slice. Finalizing target clip...")
            if raw_file != target_clip:
                if target_clip.exists():
                    target_clip.unlink()
                raw_file.rename(target_clip)
            return target_clip, meta_dict

        slice_msg = f"Slicing clip from {start}s to {end}s using FFmpeg..."
        logger.info(slice_msg)
        if log_fn:
            log_fn(slice_msg)

        ffmpeg_bin = render.get_ffmpeg_bin()
        duration = max(1, end - start)
        
        # 1. Fast stream copy slice
        cmd_copy = [
            ffmpeg_bin, "-y",
            "-ss", str(start),
            "-i", str(raw_file),
            "-t", str(duration),
            "-c", "copy",
            str(target_clip)
        ]
        res = subprocess.run(cmd_copy, capture_output=True, text=True, timeout=35)
        
        # 2. Fast transcode fallback if stream copy failed or produced empty file
        if not target_clip.exists() or target_clip.stat().st_size < 1000:
            logger.warning("Stream copy failed; falling back to ultrafast transcode slice.")
            cmd_transcode = [
                ffmpeg_bin, "-y",
                "-ss", str(start),
                "-i", str(raw_file),
                "-t", str(duration),
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                str(target_clip)
            ]
            subprocess.run(cmd_transcode, capture_output=True, text=True, timeout=60)

        # Cleanup raw unsliced file
        try:
            if raw_file != target_clip and raw_file.exists():
                raw_file.unlink()
        except Exception:
            pass

        return target_clip, meta_dict

    else:
        # No slice requested: rename raw_file to source.mp4
        target_clip = out_dir / f"source{raw_file.suffix}"
        if raw_file != target_clip:
            shutil.move(str(raw_file), str(target_clip))
        return target_clip, meta_dict
