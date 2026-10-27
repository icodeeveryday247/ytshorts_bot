import os
import logging
from pathlib import Path
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from config import YOUTUBE_CLIENT_SECRET_FILE, BASE_DIR

logger = logging.getLogger(__name__)

# YouTube API Scopes
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_FILE = BASE_DIR / "youtube_token.json"

class YouTubeUploader:
    def __init__(self, client_secret_file: str = YOUTUBE_CLIENT_SECRET_FILE):
        self.client_secret_file = client_secret_file
        self.credentials = self._authenticate(interactive=False)
        if self.credentials:
            self.youtube = build("youtube", "v3", credentials=self.credentials)
        else:
            self.youtube = None

    def _authenticate(self, interactive: bool = False):
        """Authenticates with YouTube API via OAuth2 token or interactive flow."""
        creds = None
        if os.path.exists(TOKEN_FILE):
            try:
                creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
            except Exception as e:
                logger.error(f"Error loading saved YouTube credentials: {e}")

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    logger.error(f"Error refreshing YouTube token: {e}")
                    creds = None

            if not creds and interactive and os.path.exists(self.client_secret_file):
                try:
                    flow = InstalledAppFlow.from_client_secrets_file(
                        self.client_secret_file, SCOPES
                    )
                    creds = flow.run_local_server(port=0)
                    with open(TOKEN_FILE, "w") as token_out:
                        token_out.write(creds.to_json())
                except Exception as e:
                    logger.error(f"OAuth flow error: {e}")
                    return None

        return creds

    def ensure_authenticated(self) -> bool:
        """Triggers interactive browser authentication if not already authenticated."""
        if not self.credentials or not self.credentials.valid:
            self.credentials = self._authenticate(interactive=True)
            if self.credentials:
                self.youtube = build("youtube", "v3", credentials=self.credentials)
        return self.youtube is not None

    def upload_short(self, video_path: str, title: str, description: str = "", tags: list = None) -> dict:
        """
        Uploads a generated video file as a YouTube Short.
        """
        if not self.youtube:
            return {
                "status": "error",
                "message": "YouTube API not authenticated. Please provide client_secret.json."
            }

        if tags is None:
            tags = ["Shorts", "MovieRecap", "Viral", "Cinema"]

        # Add #Shorts to title and description for YouTube Shorts placement
        if "#Shorts" not in title:
            title = f"{title} #Shorts"
        if "#Shorts" not in description:
            description = f"{description}\n\n#Shorts #Viral"

        body = {
            "snippet": {
                "title": title[:100],  # YouTube title limit 100 chars
                "description": description,
                "tags": tags,
                "categoryId": "24"  # Entertainment Category
            },
            "status": {
                "privacyStatus": "public",  # public, unlisted, or private
                "selfDeclaredMadeForKids": False
            }
        }

        try:
            media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
            request = self.youtube.videos().insert(
                part="snippet,status",
                body=body,
                media_body=media
            )

            response = None
            while response is None:
                status, response = request.next_chunk()
                if status:
                    logger.info(f"Uploading YouTube Short: {int(status.progress() * 100)}%")

            video_id = response.get("id")
            video_url = f"https://www.youtube.com/shorts/{video_id}"
            logger.info(f"Video uploaded successfully: {video_url}")

            return {
                "status": "success",
                "video_id": video_id,
                "video_url": video_url
            }
        except Exception as e:
            logger.error(f"YouTube upload error: {e}")
            return {
                "status": "error",
                "message": str(e)
            }

if __name__ == "__main__":
    uploader = YouTubeUploader()
    print("YouTube Uploader initialized. Authenticated:", uploader.youtube is not None)
