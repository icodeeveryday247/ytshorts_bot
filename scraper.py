import os
import uuid
import logging
import requests
import yt_dlp
from yt_dlp.utils import download_range_func
from config import DOWNLOADS_DIR, MAX_INPUT_DURATION

logger = logging.getLogger(__name__)

class VideoScraper:
    def __init__(self, download_dir=DOWNLOADS_DIR):
        self.download_dir = download_dir

    def resolve_url(self, url: str) -> str:
        """Expands short URLs (vt.tiktok.com, vm.tiktok.com, t.co) to canonical full URLs."""
        if any(domain in url for domain in ["vt.tiktok.com", "vm.tiktok.com", "t.co", "bit.ly"]):
            try:
                headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
                res = requests.head(url, allow_redirects=True, headers=headers, timeout=10)
                resolved = res.url
                logger.info(f"Un-shortened URL {url} -> {resolved}")
                return resolved
            except Exception as err:
                logger.warning(f"Could not resolve redirect for {url}: {err}")
        return url

    def download_video(self, url: str, start: int = None, end: int = None) -> dict:
        """
        Downloads clean video from TikTok, Instagram, Twitter, or YouTube using yt-dlp.
        Supports timestamp slicing (e.g. start=30, end=75).
        """
        canonical_url = self.resolve_url(url)
        unique_id = str(uuid.uuid4())[:8]
        output_template = os.path.join(self.download_dir, f"raw_{unique_id}.%(ext)s")

        ydl_opts_meta = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'http_headers': {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            },
        }

        try:
            logger.info(f"Inspecting video metadata: {canonical_url}")
            with yt_dlp.YoutubeDL(ydl_opts_meta) as ydl_meta:
                meta = ydl_meta.extract_info(canonical_url, download=False)
                duration = meta.get("duration") or 0
                if start is None and duration > MAX_INPUT_DURATION:
                    return {
                        "status": "error",
                        "error": f"Video duration ({int(duration)}s) exceeds limit of {MAX_INPUT_DURATION // 60} mins. Please specify a time range (e.g. `url 60-110`) or send clips under 5 mins."
                    }

            ydl_opts = {
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                'outtmpl': output_template,
                'quiet': True,
                'no_warnings': True,
                'http_headers': {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                },
                'format_sort': ['res:1080', 'ext:mp4:m4a'],
                'merge_output_format': 'mp4',
            }

            if start is not None and end is not None:
                logger.info(f"Applying timestamp slice: {start}s - {end}s")
                ydl_opts['download_ranges'] = download_range_func(None, [(start, end)])
                ydl_opts['force_keyframes_at_cuts'] = True

            logger.info(f"Downloading video from URL: {canonical_url}")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(canonical_url, download=True)
                filename = ydl.prepare_filename(info)
                # Ensure mp4 extension if merged
                if not filename.endswith('.mp4'):
                    base, _ = os.path.splitext(filename)
                    if os.path.exists(base + '.mp4'):
                        filename = base + '.mp4'

                raw_title = info.get("title", "Social Video") or "Social Video"
                clean_title = raw_title.encode('ascii', 'ignore').decode('ascii').strip()
                if not clean_title or clean_title.lower() in ["video", "sound", "original sound"]:
                    clean_title = f"Trending Clip {unique_id}"

                raw_desc = info.get("description", "") or ""
                clean_desc = raw_desc.encode('ascii', 'ignore').decode('ascii').strip()[:300]

                return {
                    "status": "success",
                    "filepath": filename,
                    "title": clean_title,
                    "description": clean_desc,
                    "duration": info.get("duration", 0),
                    "uploader": info.get("uploader", "Unknown"),
                    "original_url": canonical_url
                }
        except Exception as e:
            logger.error(f"Error downloading video: {e}")
            return {
                "status": "error",
                "error": str(e)
            }

if __name__ == "__main__":
    # Quick Test Handler
    import sys
    if len(sys.argv) > 1:
        scraper = VideoScraper()
        res = scraper.download_video(sys.argv[1])
        print("Result:", res)
