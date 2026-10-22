# 🎬 Shorts Studio Pro (Telegram Bot & Mini App Engine)

An AI-powered video automation engine that transforms long-form clips, social media videos, and camera roll footage into high-retention, monetizable **9:16 YouTube Shorts**.

Includes a native **Telegram Bot** and a full-featured **Telegram Mini App (Web App)** with visual timeline trimming and high-capacity file uploads up to **500 MB** (bypassing Telegram's 20MB cloud bot limit).

---

## 🌟 Key Features

### 🚀 1. Telegram Mini App (Web App)
* **Bypasses 20MB Telegram Limit**: Upload large 1080p and 4K video files up to **500 MB** directly from your phone or desktop.
* **Interactive Timeline Scrubber**: Visual dual-handle range slider to scrub through 15-minute videos and isolate the exact 15–55s viral cut.
* **Live In-App Video Preview**: Instant player with duration validation, preset cards, and audio volume sliders.
* **Real-time Pipeline Tracker**: Live animated progress modal showing upload, AI multimodal analysis, TTS, and FFmpeg render stages.
* **Dual Delivery**: Direct 1080p browser download and 1-click YouTube publish.

### 🧠 2. Multimodal AI Narration (Gemini Vision)
* **Visual Frame Sampling**: Samples 2–3 keyframe thumbnails via FFmpeg so Gemini actually **sees the video** instead of blindly guessing from titles.
* **Viral Hook Scriptwriting**: Generates spoken-word scripts tailored to video duration, with an irresistible hook in the first sentence.
* **SEO Metadata**: High-CTR YouTube Shorts titles, descriptions, and viral hashtags.

### 🎬 3. Adaptive 9:16 FFmpeg Rendering Engine
* **Adaptive Aspect-Ratio Layout**:
  * **Vertical (9:16) Clips**: Automatically detected — scales directly and skips the background blur stack for a **2.5x render speedup**.
  * **Horizontal (16:9) Clips**: Smart blurred-background stack with darkened 35px boxblur background and sharp centered foreground.
* **Studio-Grade Dynamic Audio Ducking**: Sidechain audio ducking dips background audio smoothly when narrator speaks and gently swells during pauses.
* **YouTube Shorts Safe-Zone Captions**: Word-by-word karaoke bouncing subtitles placed in the vertical middle third (`MarginV: 780`) to avoid collision with YouTube mobile UI.

### 🤖 5. Multi-Platform Social Watcher & Cross-Poster
* **Real-time Feed Ingestion**: Automatically monitors TikTok, Instagram, Twitter/X, and YouTube channels for new uploads.
* **Smart Deduplication (SQLite)**: Tracks every processed video ID to guarantee that a post is never re-processed or uploaded twice.
* **Dual Posting Modes**:
  * 🛡️ **Mode A: Human-in-the-Loop Approval (Recommended)**: As soon as a clip is detected, it formats into 9:16, generates AI metadata, and sends the preview directly to your private Telegram chat with 1-tap `[Approve]`, `[Edit]`, and `[Discard]` buttons.
  * ⚡ **Mode B: 100% Real-Time Auto-Pilot**: Autonomous. Directly renders and uploads to YouTube Shorts in real-time.
* **Chat & Mini App Controls**:
  * `/mode` — Toggle between Approval Mode and Auto-Pilot.
  * `/watch add <platform> <@handle>` — Add accounts to monitor.
  * `/watch check` — Manually trigger an immediate scan.
  * `/privacy` — Set default YouTube privacy (`private`, `unlisted`, `public`).

---

## 📁 Architecture Overview

```
yt_shorts_telegram_bot/
├── config.py              # Centralized environment, presets, paths, and server settings
├── bot.py                 # Telegram Bot controller, approval notifications, & commands
├── server.py              # aiohttp async web server for Mini App & monitoring REST API
├── requirements.txt       # Project dependencies
├── pipeline/              # Modular pipeline package
│   ├── db.py              # SQLite storage for monitored accounts, post history, & settings
│   ├── watcher.py         # Multi-platform background scanner & auto-dispatcher
│   ├── ingest.py          # Multi-source scraper (TikTok, Instagram, Twitter, YouTube CC)
│   ├── script.py          # Gemini Vision keyframe extraction & SEO scriptwriting
│   ├── tts.py             # edge-tts neural voiceover with word boundary timestamps
│   ├── captions.py        # ASS karaoke pop subtitle generator in YouTube safe zone
│   ├── render.py          # Adaptive FFmpeg 9:16 render with dynamic ducking
│   └── upload.py          # YouTube Data API OAuth uploader
└── webapp/                # Telegram Mini App (Web App) frontend
    ├── index.html         # Rich UI with dropzone, scrubber, and watcher management tab
    ├── style.css          # Glassmorphic dark-mode styling with micro-animations
    └── app.js             # Telegram WebApp SDK, chunked uploads, & monitor API client
```

---

## 🚀 Quick Start Guide

### 1. Install Dependencies
Ensure you have `ffmpeg` installed on your system, then install Python requirements:
```bash
pip install -r requirements.txt
```

### 2. Configure Credentials (`.env`)
Create or edit your `.env` file:
```env
# Telegram Bot Token from @BotFather
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here

# Google Gemini API Key from Google AI Studio
GEMINI_API_KEY=your_gemini_api_key_here

# Mini App Server Configuration
WEBAPP_HOST=0.0.0.0
WEBAPP_PORT=8080
# Optional: Set your public HTTPS tunnel (e.g. ngrok) to test the Mini App on your phone:
WEBAPP_URL=https://your-domain.ngrok-free.app

# Optional defaults
DEFAULT_WATERMARK=@MyShortsChannel
DEFAULT_VOICE=en-US-ChristopherNeural
YOUTUBE_PRIVACY=private
```

### 3. Run the Unified Bot & Mini App Server
```bash
python bot.py
```
This automatically launches:
1. The **Telegram Bot** polling service.
2. The **Mini App Web Server** at `http://localhost:8080`.

---

## 📱 How to Use Telegram Mini App on Your Phone

Telegram Mini Apps require an HTTPS URL. For local development:
1. Run `ngrok http 8080` (or `cloudflared tunnel --url http://localhost:8080`).
2. Copy the `https://...` URL into `WEBAPP_URL` in your `.env`.
3. In Telegram, talk to [@BotFather](https://t.me/botfather):
   - Send `/mybots` → select your bot → **Bot Settings** → **Menu Button** → **Configure Menu Button**.
   - Set the URL to your `WEBAPP_URL` and title to `🚀 Shorts Studio`.
4. Open your bot in Telegram and tap **🚀 Launch Shorts Studio**!

---

## 🤖 Available Bot Commands

* `/start` - Displays welcome guide, launches Mini App, and configures chat menu.
* `/settings` - Shows active Gemini model, YouTube OAuth status, and resolution settings.
* `/clean` - Purges old cached job directories to free up disk space.
