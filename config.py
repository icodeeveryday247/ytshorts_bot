import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Directories
BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = BASE_DIR / "work"
WEBAPP_DIR = BASE_DIR / "webapp"
OBSIDIAN_VAULT_DIR = BASE_DIR / os.getenv("OBSIDIAN_VAULT_DIR", "yt_shorts_vault")
WORK_DIR.mkdir(parents=True, exist_ok=True)
WEBAPP_DIR.mkdir(parents=True, exist_ok=True)
OBSIDIAN_VAULT_DIR.mkdir(parents=True, exist_ok=True)

# InsForge Cloud Backend & Storage
INSFORGE_PROJECT_ID = os.getenv("INSFORGE_PROJECT_ID", "5c799329-be41-41dd-98a7-9875323cff20")
INSFORGE_HOST = os.getenv("INSFORGE_HOST", "https://zy434zs8.us-east.insforge.app")
INSFORGE_API_KEY = os.getenv("INSFORGE_API_KEY", "")
INSFORGE_DATABASE_URL = os.getenv("INSFORGE_DATABASE_URL", "")
INSFORGE_STORAGE_BUCKET = os.getenv("INSFORGE_STORAGE_BUCKET", "shorts-media")
INSFORGE_S3_ACCESS_KEY = os.getenv("INSFORGE_S3_ACCESS_KEY", "")
INSFORGE_S3_SECRET_KEY = os.getenv("INSFORGE_S3_SECRET_KEY", "")

# n8n Cloud Configuration
N8N_URL = os.getenv("N8N_URL", "https://jaydenspark.app.n8n.cloud/")
N8N_API_KEY = os.getenv("N8N_API_KEY", "")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "shorts_studio_secure_key_2026")

# Cobalt Turbo Downloader
COBALT_API_URL = os.getenv("COBALT_API_URL", "").rstrip("/")
COBALT_API_KEY = os.getenv("COBALT_API_KEY", "")
COBALT_INSTANCES = [x.strip() for x in os.getenv("COBALT_INSTANCES", "").split(",") if x.strip()]
COBALT_TIMEOUT = int(os.getenv("COBALT_TIMEOUT", "25"))

# Telegram & Gemini Credentials
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "7035191872").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-3.8-flash"]
ALLOWED_USER_IDS = {int(x) for x in os.getenv("ALLOWED_USER_IDS", "7035191872").split(",") if x.strip()}

# YouTube API Credentials
YOUTUBE_CLIENT_SECRET_FILE = Path(os.getenv("YOUTUBE_CLIENT_SECRET_FILE", str(BASE_DIR / "client_secret.json")))
YOUTUBE_TOKEN_FILE = BASE_DIR / "youtube_token.json"
YOUTUBE_PRIVACY = os.getenv("YOUTUBE_PRIVACY", "private")  # Default to private for safe review & quota compliance

# Session Cookies for TikTok, Twitter/X, Instagram (Netscape cookies.txt format)
COOKIES_FILE = BASE_DIR / "cookies.txt"

if os.getenv("YOUTUBE_TOKEN_JSON") and not YOUTUBE_TOKEN_FILE.exists():
    try:
        YOUTUBE_TOKEN_FILE.write_text(os.getenv("YOUTUBE_TOKEN_JSON"), encoding="utf-8")
    except Exception:
        pass

if os.getenv("YOUTUBE_CLIENT_SECRET_JSON") and not YOUTUBE_CLIENT_SECRET_FILE.exists():
    try:
        YOUTUBE_CLIENT_SECRET_FILE.write_text(os.getenv("YOUTUBE_CLIENT_SECRET_JSON"), encoding="utf-8")
    except Exception:
        pass

# Branding & Captions
DEFAULT_WATERMARK = os.getenv("DEFAULT_WATERMARK", "@MyShortsChannel")
DEFAULT_VOICE = os.getenv("DEFAULT_VOICE", "en-US-ChristopherNeural")
CAPTION_FONT = os.getenv("CAPTION_FONT", "Arial")

# WebApp & Server Configuration
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "0.0.0.0")
WEBAPP_PORT = int(os.getenv("PORT", os.getenv("WEBAPP_PORT", "8080")))
WEBAPP_URL = os.getenv("WEBAPP_URL", os.getenv("RENDER_EXTERNAL_URL", "")).rstrip("/")  # Fallback to Render URL
MAX_UPLOAD_SIZE = 500 * 1024 * 1024  # 500 MB upload limit for Mini App (solves Telegram 20MB bot limit!)

# n8n Automation Engine & Webhooks
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "").strip()

# Video Specifications
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_LANDSCAPE_WIDTH = 1920
TARGET_LANDSCAPE_HEIGHT = 1080
TARGET_FPS = 30
MAX_SHORT_DURATION = 180   # Ceiling for YouTube Shorts (YouTube officially expanded Shorts up to 3 mins / 180s)
MAX_LONG_DURATION = 3600   # Ceiling for Long-Form Videos (Up to 60 minutes)
MAX_INPUT_DURATION = 3600  # 60 minutes max source video length
BITRATE = "3500k"
JOB_TTL_SECONDS = 86400    # 24 hours before cleaning up old job work directories

# Presets
PRESETS = {
    "gist": {
        "title": "🔥 Celebrity Gist & Entertainment",
        "voice": "en-US-ChristopherNeural",
        "grade": "eq=contrast=1.12:saturation=1.20:gamma=0.98",
        "prompt": "You are a lively, witty celebrity gist and entertainment commentator for BRAT GIST & ENTERTAINMENT. Break down the celebrity drama, event highlights, and viral reactions with contagious energy and suspense.",
        "bg_volume": 0.16
    },
    "recap": {
        "title": "🎬 Film Recap & Story",
        "voice": "en-US-GuyNeural",
        "grade": "eq=contrast=1.10:saturation=1.20:gamma=0.97,vignette=PI/6",
        "prompt": "You are a dramatic cinema narrator. Tell what is happening and why it matters with cinematic suspense.",
        "bg_volume": 0.14
    },
    "motivation": {
        "title": "⚡ High-Impact Motivation",
        "voice": "en-US-ChristopherNeural",
        "grade": "eq=contrast=1.12:saturation=1.05:brightness=-0.02,vignette=PI/5",
        "prompt": "You are an intense motivational speaker. Write a powerful message about discipline and perseverance; draw a real lesson with zero empty platitudes.",
        "bg_volume": 0.16
    },
    "history": {
        "title": "🏛️ History & Mystery",
        "voice": "en-GB-RyanNeural",
        "grade": "eq=contrast=1.05:saturation=0.85,colorbalance=rs=0.05:bs=-0.04",
        "prompt": "You are a mysterious documentary narrator. Provide historical context: who, when, why it mattered, and one jaw-dropping detail.",
        "bg_volume": 0.12
    },
    "facts": {
        "title": "🤯 Did You Know / Facts",
        "voice": "en-US-AriaNeural",
        "grade": "eq=contrast=1.08:saturation=1.25",
        "prompt": "You are a fast-paced science and trivia host. Lead with the most surprising fact, then break down the secret behind it fast.",
        "bg_volume": 0.15
    },
    "quick_transform": {
        "title": "🚀 Quick Polish (No Voiceover)",
        "voice": None,
        "grade": "eq=contrast=1.08:saturation=1.20",
        "prompt": None,
        "bg_volume": 1.0
    }
}

# Assets & Watermark Image
ASSETS_DIR = BASE_DIR / "assets"
DEFAULT_WATERMARK_IMAGE = ASSETS_DIR / "watermark.png"
WATERMARK_POSITIONS = {
    "top": "(W-w)/2:110",
    "middle": "(W-w)/2:(H-h)/2",
    "bottom": "(W-w)/2:H-h-420"
}

# Curated Cinematic Color Grades
COLOR_GRADES = {
    "capcut_viral": {
        "title": "🔥 CapCut Viral (Teal & Orange)",
        "desc": "The exact viral formula: +18 contrast, -12 desaturated tones, warm skin, teal shadows, texture sharpen & vignette",
        "filter": "eq=contrast=1.18:saturation=0.88:brightness=-0.03:gamma=0.96,colorbalance=rs=0.05:gs=-0.01:bs=-0.04:rm=-0.03:gm=0.01:bm=0.04,unsharp=5:5:0.75:5:5:0.0,vignette=PI/7"
    },
    "warm_blockbuster": {
        "title": "🎬 Blockbuster Warm",
        "desc": "Rich contrast, warm cinematic highlights, texture sharpening & subtle vignette",
        "filter": "eq=contrast=1.12:saturation=1.20:gamma=0.96,colorbalance=rs=0.04:bs=-0.03,unsharp=5:5:0.6:5:5:0.0,vignette=PI/6"
    },
    "moody_cyber": {
        "title": "🌌 Cyberpunk / Cold Moody",
        "desc": "Cool blue shadows with crisp punchy highlights & edge clarity",
        "filter": "eq=contrast=1.15:saturation=1.10,colorbalance=rs=-0.05:gs=-0.02:bs=0.08,unsharp=5:5:0.6:5:5:0.0,vignette=PI/5"
    },
    "vintage_film": {
        "title": "📼 Vintage 35mm Film",
        "desc": "Soft warm retro tones, classic film contrast & subtle grain sharpness",
        "filter": "eq=contrast=1.04:saturation=0.88:gamma=1.02,colorbalance=rs=0.06:gs=0.02:bs=-0.06,unsharp=3:3:0.4:3:3:0.0"
    },
    "ultra_vibrant": {
        "title": "⚡ Ultra Vibrant (Social Pop)",
        "desc": "High saturation and brightness optimized for mobile OLED screens with enhanced sharpness",
        "filter": "eq=contrast=1.10:saturation=1.35:brightness=0.01,unsharp=5:5:0.6:5:5:0.0"
    },
    "gritty_dark": {
        "title": "🌑 Dark & Gritty Thriller",
        "desc": "Dramatic high contrast with muted shadows for suspense & crisp facial texture",
        "filter": "eq=contrast=1.22:saturation=0.75:brightness=-0.03,unsharp=5:5:0.8:5:5:0.0,vignette=PI/4"
    },
    "clean_original": {
        "title": "✨ Clean Original (No Grade)",
        "desc": "Maintains 100% original colors with subtle high-definition texture sharpening",
        "filter": "unsharp=5:5:0.5:5:5:0.0"
    }
}

