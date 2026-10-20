"""Source video ingestion, license verification, and timestamp-based downloading."""
import os
import re
import html
import json
import logging
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
import yt_dlp
from yt_dlp.utils import download_range_func

logger = logging.getLogger(__name__)

YT_CC = "Creative Commons Attribution license (reuse allowed)"
ARCHIVE_OK = [
    (r"creativecommons\.org/publicdomain/(zero|mark)", "Public Domain / CC0"),
    (r"creativecommons\.org/licenses/by/", "CC BY"),
    (r"creativecommons\.org/licenses/by-sa/", "CC BY-SA"),
]
COMMONS_OK = re.compile(r"^(public domain|cc0|pd\b|cc[ -]by(?:[ -]sa)?\s*\d)", re.I)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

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
        return SourceInfo(False, f"Could not inspect video stream ({e})")


def download_clip(source_url: str, out_dir: Path, start: int = None, end: int = None) -> tuple[Path, dict]:
    """
    Downloads clean video stream with optional timestamp slicing directly into the job directory.
    Returns (video_path, metadata_dict).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    canonical_url = resolve_url(source_url)
    
    opts = {
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "merge_output_format": "mp4",
        "quiet": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "http_headers": UA
    }

    if start is not None and end is not None:
        opts["download_ranges"] = download_range_func(None, [(start, end)])
        opts["force_keyframes_at_cuts"] = True

    meta_dict = {}
    with yt_dlp.YoutubeDL(opts) as ydl:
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

    for p in out_dir.glob("source.*"):
        if p.suffix.lower() in [".mp4", ".mkv", ".mov", ".webm"]:
            return p, meta_dict
            
    raise FileNotFoundError("Video file was not created by yt-dlp")
