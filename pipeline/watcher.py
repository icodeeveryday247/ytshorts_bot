"""Automated Social Media Account Watcher & Real-Time Content Ingestion Engine."""
import os
import re
import uuid
import time
import json
import asyncio
import logging
from pathlib import Path
import yt_dlp

import config
from pipeline import db, ingest, script, tts, captions, render, upload

logger = logging.getLogger(__name__)

# User-Agent for social scraping
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

def extract_latest_posts(target_url: str, limit: int = 3) -> list[dict]:
    """
    Scrapes the latest video entries from a channel or user profile without downloading video files.
    Returns list of dicts: [{'video_id': ..., 'url': ..., 'title': ..., 'uploader': ...}]
    """
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': 'in_playlist',
        'playlist_items': f'1-{limit}',
        'skip_download': True,
        'socket_timeout': 25,
        'http_headers': {'User-Agent': UA}
    }

    results = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)
            if not info:
                return []

            entries = info.get('entries') or []
            # In case the URL was a single video instead of a playlist/channel
            if not entries and info.get('id'):
                entries = [info]

            for entry in entries:
                if not entry:
                    continue
                v_id = str(entry.get('id') or '')
                if not v_id:
                    continue

                v_url = entry.get('url') or ''
                if v_url and not (v_url.startswith('http://') or v_url.startswith('https://')):
                    # If relative URL, reconstruct from host
                    if 'tiktok.com' in target_url:
                        v_url = f"https://www.tiktok.com/@{entry.get('uploader') or 'user'}/video/{v_id}"
                    elif 'youtube.com' in target_url or 'youtu.be' in target_url:
                        v_url = f"https://www.youtube.com/shorts/{v_id}"
                    else:
                        v_url = f"https://{v_url.lstrip('/')}"
                elif not v_url:
                    if 'youtube.com' in target_url:
                        v_url = f"https://www.youtube.com/shorts/{v_id}"
                    else:
                        v_url = target_url

                results.append({
                    'video_id': v_id,
                    'url': v_url,
                    'title': entry.get('title') or "Trending Video",
                    'uploader': entry.get('uploader') or info.get('uploader') or "Original Creator"
                })

    except Exception as e:
        logger.warning(f"Error fetching latest posts from {target_url}: {e}")

    return results

async def process_detected_post(source: dict, post_meta: dict, bot_app=None) -> dict:
    """
    Downloads, formats, generates AI SEO metadata, and either queues for approval or auto-publishes.
    """
    platform = source["platform"]
    v_id = post_meta["video_id"]
    source_url = post_meta["url"]
    raw_title = post_meta["title"]
    uploader = post_meta["uploader"]
    preset_key = source.get("preset") or db.get_setting("default_preset", "quick_transform")

    # Record detection in DB
    job_id = f"auto_{uuid.uuid4().hex[:6]}"
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    post_id = db.record_post(
        source_id=source["id"],
        platform=platform,
        video_id=v_id,
        source_url=source_url,
        title=raw_title,
        uploader=uploader,
        job_dir=str(job_dir)
    )

    try:
        db.update_post(post_id, status="ingesting")
        logger.info(f"Ingesting new detected post [{platform}] {v_id}: {raw_title}")

        # 1. Download video clip
        clip_path, meta_dict = await asyncio.to_thread(
            ingest.download_clip, source_url, job_dir
        )
        clip_title = meta_dict.get("title") or raw_title

        dur_info = await asyncio.to_thread(render.probe_video_stream, clip_path)
        effective_dur = min(max(dur_info["duration"], 10.0), config.MAX_SHORT_DURATION)

        # 2. Generate SEO Title, Description, and Tags
        db.update_post(post_id, status="generating_metadata")
        preset = config.PRESETS.get(preset_key, config.PRESETS["quick_transform"])
        
        script_data = None
        voice_file = None
        ass_file = None
        voice_delay_sec = 0.0
        chosen_audio_mode = "original_only"

        # Safe attribution formatting
        platform_name = platform.replace("_", " ").title()
        uploader_tag = f"@{uploader.lstrip('@')}" if uploader and uploader != "Original Creator" else platform_name
        
        if preset_key != "quick_transform" and config.GEMINI_API_KEY:
            script_data = await asyncio.to_thread(
                script.generate_script,
                title=clip_title,
                mode=preset_key,
                note="",
                seconds=effective_dur,
                video_path=clip_path,
                job_dir=job_dir,
                source_meta=meta_dict
            )
            voice = preset.get("voice", config.DEFAULT_VOICE)
            voice_path = job_dir / "voice.mp3"
            ass_path = job_dir / "cap.ass"
            
            words = await tts.synthesize_voiceover(script_data["narration"], voice, voice_path)
            captions.write_karaoke_ass(words, ass_path, watermark=config.DEFAULT_WATERMARK, time_offset=0.0)
            voice_file = "voice.mp3"
            ass_file = "cap.ass"
            chosen_audio_mode = "full_ai"

            seo_title = script_data.get("title", f"{clip_title[:60]} #Shorts")
            seo_desc = script_data.get("description", "")
            if not f"Credit: {uploader_tag}" in seo_desc:
                seo_desc += f"\n\nCredit: {uploader_tag} ({platform_name})\nSource: {source_url}\n#Shorts #Viral"
            seo_tags = script_data.get("hashtags", ["Shorts", "Viral", platform])
        else:
            # Fast SEO without AI narration override
            clean_title = re.sub(r'[^\w\s-]', '', clip_title).strip()
            seo_title = f"{clean_title[:55]} #Shorts" if clean_title else f"Trending {platform_name} Short #Shorts"
            seo_desc = (
                f"🎥 Originally created by {uploader_tag} on {platform_name}.\n"
                f"🔗 Original Video: {source_url}\n\n"
                f"Curated for you. Follow for daily entertainment clips and shorts!\n\n"
                f"#Shorts #Viral #{platform_name} #Trending"
            )
            seo_tags = ["Shorts", "Viral", "Trending", platform_name.replace(" ", "")]
            ass_path = job_dir / "watermark.ass"
            captions.write_karaoke_ass([], ass_path, watermark=config.DEFAULT_WATERMARK)
            voice_file = None
            ass_file = "watermark.ass"

        # 3. Render 9:16 Short
        db.update_post(post_id, status="rendering")
        out_path = await asyncio.to_thread(
            render.render_short,
            job_dir=job_dir,
            clip_filename=clip_path.name,
            voice_filename=voice_file,
            subtitles_filename=ass_file,
            out_filename="short.mp4",
            mode=preset_key,
            color_grade="capcut_viral" if preset_key == "gist" else "clean_original",
            watermark_pos="top",
            video_format="short",
            audio_mode=chosen_audio_mode,
            voice_delay_sec=voice_delay_sec,
            watermark_style="cover"
        )

        db.update_post(
            post_id,
            rendered_video_path=str(out_path),
            seo_title=seo_title,
            seo_desc=seo_desc,
            seo_tags=seo_tags
        )

        # 4. Determine Posting Mode
        source_mode = source.get("mode_override")
        effective_mode = source_mode if source_mode in ("approval", "autopilot") else db.get_setting("global_mode", "approval")

        if effective_mode == "autopilot":
            # Mode B: 100% Real-Time Auto-Pilot
            db.update_post(post_id, status="uploading")
            logger.info(f"⚡ [Mode B: Auto-Pilot] Uploading post {post_id} to YouTube...")
            privacy = db.get_setting("youtube_privacy", config.YOUTUBE_PRIVACY or "private")
            
            res = await asyncio.to_thread(
                upload.upload_short,
                video_path=out_path,
                title=seo_title,
                description=seo_desc,
                tags=seo_tags
            )

            if res.get("status") == "success":
                db.update_post(
                    post_id,
                    status="posted",
                    youtube_video_id=res.get("video_id", ""),
                    youtube_url=res.get("video_url", "")
                )
                logger.info(f"🎉 Auto-Pilot published post {post_id} -> {res.get('video_url')}")

                # Sync to Obsidian Published Vault
                try:
                    from pipeline import obsidian_sync
                    obsidian_sync.save_short_to_obsidian({
                        "title": seo_title,
                        "youtube_url": res.get("video_url", ""),
                        "source_url": source_url,
                        "topic_title": clip_title,
                        "narration": script_data.get("narration", "") if script_data else "",
                        "description": seo_desc,
                        "hashtags": seo_tags
                    }, status="published")
                except Exception as obs_e:
                    logger.debug(f"Obsidian sync notice: {obs_e}")

                # Notify Telegram user
                chat_id = db.get_setting("notification_chat_id")
                if bot_app and chat_id:
                    msg = (
                        f"⚡ **[Auto-Pilot] New Short Published!**\n\n"
                        f"📌 **Source**: {platform_name} ({uploader_tag})\n"
                        f"✨ **Title**: {seo_title}\n"
                        f"🔗 [Watch on YouTube]({res.get('video_url')})\n"
                        f"🔒 **Privacy**: `{privacy}`"
                    )
                    try:
                        await bot_app.bot.send_message(chat_id=int(chat_id), text=msg, parse_mode="Markdown")
                    except Exception as err:
                        logger.warning(f"Could not send Telegram auto-pilot notification: {err}")

                return {"status": "posted", "post_id": post_id, "youtube_url": res.get("video_url")}
            else:
                db.update_post(post_id, status="failed", error_message=res.get("message", "Upload error"))
                return {"status": "failed", "post_id": post_id, "error": res.get("message")}

        else:
            # Mode A: Human-in-the-Loop Approval (Recommended)
            db.update_post(post_id, status="pending_approval")
            logger.info(f"🛡️ [Mode A: Approval] Post {post_id} rendered and waiting for approval.")

            # Sync to Obsidian Queue Vault
            try:
                from pipeline import obsidian_sync
                obsidian_sync.save_short_to_obsidian({
                    "title": seo_title,
                    "youtube_url": "",
                    "source_url": source_url,
                    "topic_title": clip_title,
                    "narration": script_data.get("narration", "") if script_data else "",
                    "description": seo_desc,
                    "hashtags": seo_tags
                }, status="queued")
            except Exception as obs_e:
                logger.debug(f"Obsidian sync notice: {obs_e}")

            # Send preview to Telegram chat with inline approval buttons
            chat_id = db.get_setting("notification_chat_id")
            if bot_app and chat_id:
                await send_approval_notification(bot_app, int(chat_id), post_id, out_path, seo_title, seo_desc, platform_name, uploader_tag, source_url)

            return {"status": "pending_approval", "post_id": post_id}

    except Exception as e:
        logger.exception(f"Error processing post {v_id}: {e}")
        db.update_post(post_id, status="failed", error_message=str(e)[:300])
        return {"status": "error", "post_id": post_id, "error": str(e)}

async def send_approval_notification(bot_app, chat_id: int, post_id: int, video_path: Path, title: str, desc: str, platform_name: str, uploader_tag: str, source_url: str):
    """Sends interactive approval notification to the user's Telegram."""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    caption = (
        f"🎬 **[APPROVAL REQUIRED] New Video Ready!**\n\n"
        f"📌 **Source**: {platform_name} ({uploader_tag})\n"
        f"🔗 [Original Post]({source_url})\n\n"
        f"✨ **Title**: {title}\n"
        f"📝 **Description**:\n_{desc[:300]}..._\n\n"
        f"👇 Select an action below:"
    )

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚀 Approve & Publish", callback_data=f"auto_appr:{post_id}"),
            InlineKeyboardButton("❌ Discard", callback_data=f"auto_disc:{post_id}")
        ],
        [
            InlineKeyboardButton("✏️ Edit Title", callback_data=f"auto_edittitle:{post_id}"),
            InlineKeyboardButton("📝 Edit Desc", callback_data=f"auto_editdesc:{post_id}")
        ]
    ])

    try:
        with open(video_path, "rb") as vf:
            await bot_app.bot.send_video(
                chat_id=chat_id,
                video=vf,
                caption=caption[:1024],
                parse_mode="Markdown",
                reply_markup=kb,
                supports_streaming=True,
                width=config.TARGET_WIDTH,
                height=config.TARGET_HEIGHT
            )
    except Exception as e:
        logger.error(f"Failed to send Telegram approval video: {e}")
        # Fallback to text message if video fails (e.g. file size limit)
        await bot_app.bot.send_message(
            chat_id=chat_id,
            text=caption[:4000],
            parse_mode="Markdown",
            reply_markup=kb
        )

async def check_all_monitored_sources(bot_app=None) -> dict:
    """Scans all active monitored accounts for new posts."""
    sources = db.list_sources(enabled_only=True)
    if not sources:
        logger.info("No active monitored sources configured.")
        return {"sources_checked": 0, "new_posts": 0}

    logger.info(f"🔍 Scanning {len(sources)} active monitored sources for new posts...")
    total_new = 0

    for source in sources:
        try:
            s_id = source["id"]
            target_url = source["target_url"]
            logger.info(f"Checking source #{s_id}: {source['name']} ({target_url})")
            
            posts = await asyncio.to_thread(extract_latest_posts, target_url, limit=3)
            db.update_source_last_checked(s_id)

            for post in posts:
                v_id = post["video_id"]
                if not db.is_post_processed(source["platform"], v_id):
                    logger.info(f"✨ New post detected from {source['name']}: {v_id} ({post['title']})")
                    total_new += 1
                    # Process asynchronously
                    asyncio.create_task(process_detected_post(source, post, bot_app))

        except Exception as e:
            logger.error(f"Error checking source #{source.get('id')}: {e}")

    return {"sources_checked": len(sources), "new_posts": total_new}

async def start_watcher_background_loop(bot_app=None):
    """Background task that runs continuously, scanning sources at configured intervals."""
    logger.info("🟢 Social Media Watcher Background Loop started.")
    while True:
        try:
            interval_mins = int(db.get_setting("check_interval_minutes", "15"))
            interval_secs = max(interval_mins * 60, 120)  # At least 2 minutes between checks
            
            await check_all_monitored_sources(bot_app)
            await asyncio.sleep(interval_secs)
        except asyncio.CancelledError:
            logger.info("Watcher background loop cancelled.")
            break
        except Exception as e:
            logger.error(f"Watcher loop exception: {e}")
            await asyncio.sleep(60)
