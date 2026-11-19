"""YouTube Data API Shorts Uploader with quota safety and OAuth refresh."""
import os
import json
import logging
from pathlib import Path
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
import config

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def get_credentials(interactive: bool = False) -> Credentials | None:
    """Retrieves valid YouTube OAuth2 credentials or refreshes expired token."""
    creds = None
    if not config.YOUTUBE_TOKEN_FILE.exists():
        env_token = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
        if env_token:
            try:
                import json
                token_data = json.loads(env_token)
                creds = Credentials.from_authorized_user_info(token_data, SCOPES)
                config.YOUTUBE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
                config.YOUTUBE_TOKEN_FILE.write_text(json.dumps(token_data), encoding="utf-8")
                logger.info("Loaded YouTube credentials from YOUTUBE_TOKEN_JSON environment variable.")
            except Exception as e:
                logger.error(f"Error loading YouTube token from YOUTUBE_TOKEN_JSON: {e}")

    if not creds and config.YOUTUBE_TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(config.YOUTUBE_TOKEN_FILE), SCOPES)
        except Exception as e:
            logger.error(f"Error loading YouTube token file: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                config.YOUTUBE_TOKEN_FILE.write_text(creds.to_json())
                logger.info("Refreshed expired YouTube OAuth token.")
            except Exception as e:
                logger.error(f"Failed to refresh YouTube token: {e}")
                creds = None

        if not creds and interactive and config.YOUTUBE_CLIENT_SECRET_FILE.exists():
            try:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(config.YOUTUBE_CLIENT_SECRET_FILE), SCOPES
                )
                print("\n" + "="*60, flush=True)
                print("[AUTH] Starting YouTube OAuth authorization on port 8090...", flush=True)
                print("Please sign in with your YouTube channel account in the browser.", flush=True)
                print("="*60 + "\n", flush=True)
                creds = flow.run_local_server(
                    port=8090,
                    prompt="consent",
                    access_type="offline",
                    open_browser=True
                )
                config.YOUTUBE_TOKEN_FILE.write_text(creds.to_json())
                logger.info("Generated new YouTube credentials via OAuth flow.")
            except Exception as e:
                logger.error(f"Interactive OAuth flow failed: {e}")
                return None

    return creds


def upload_short(video_path: Path, title: str, description: str, tags: list[str], privacy: str = None) -> dict:
    """Uploads rendered MP4 file to YouTube as a Short."""
    creds = get_credentials(interactive=False)
    if not creds:
        return {
            "status": "error",
            "needs_reauth": True,
            "message": (
                "YouTube authorization expired or missing. "
                "Open the WebApp → Auto-Watcher & Publishing → YouTube Channel Authorization card "
                "and click '🔐 Re-Authenticate with Google' to reconnect directly in your browser."
            )
        }

    if "#Shorts" not in title:
        title = f"{title} #Shorts"
    if "#Shorts" not in description:
        description = f"{description}\n\n#Shorts #Viral"

    effective_privacy = privacy or config.YOUTUBE_PRIVACY or "private"

    yt = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags or ["Shorts", "Viral"],
            "categoryId": "24"
        },
        "status": {
            "privacyStatus": effective_privacy,
            "selfDeclaredMadeForKids": False
        }
    }

    try:
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
        request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
        
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"Uploading to YouTube: {int(status.progress() * 100)}%")

        video_id = response.get("id")
        video_url = f"https://youtube.com/shorts/{video_id}"
        logger.info(f"Uploaded successfully to YouTube: {video_url} ({effective_privacy})")
        return {
            "status": "success",
            "video_id": video_id,
            "video_url": video_url,
            "privacy": effective_privacy
        }
    except Exception as e:
        err = str(e)
        logger.error(f"YouTube upload error: {err}")
        if "quotaExceeded" in err:
            err = "YouTube API daily quota exceeded (unverified apps allow ~6 uploads/day). Try again tomorrow or upload manually!"
        return {
            "status": "error",
            "message": err
        }

if __name__ == "__main__":
    c = get_credentials(interactive=True)
    if c:
        print("Successfully authorized YouTube OAuth! Token stored in", config.YOUTUBE_TOKEN_FILE)
    else:
        print("Authorization failed. Ensure client_secret.json is in your root directory.")
