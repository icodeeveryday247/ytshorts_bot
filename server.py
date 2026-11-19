"""Asynchronous HTTP Web Server powering Telegram Mini App & High-Capacity Uploads."""
import os
import json
import uuid
import time
import asyncio
import logging
from pathlib import Path
from aiohttp import web
from PIL import Image, ImageDraw
import config
from pipeline import ingest, script, tts, captions, render, upload, story_generator, insforge_client

logger = logging.getLogger(__name__)

# Suppress high-frequency HTTP polling from spamming Render log console
logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

# In-memory tracking of active jobs & global system log ring buffer
JOBS = {}
SYSTEM_LOGS = []
RENDER_SEMAPHORE = asyncio.Semaphore(1)  # Concurrency limit for CPU-intensive FFmpeg renders only

def log_event(job_id: str, message: str, level: str = "INFO"):
    """Appends event to in-memory system log and job log, and emits to stdout for Render."""
    timestamp = time.strftime("%H:%M:%S")
    formatted = f"[{timestamp}] [{level}] [{job_id}] {message}"
    SYSTEM_LOGS.append(formatted)
    if len(SYSTEM_LOGS) > 300:
        SYSTEM_LOGS.pop(0)

    job = JOBS.get(job_id)
    if job:
        job.setdefault("logs", [])
        job["logs"].append(f"[{timestamp}] {message}")
        if len(job["logs"]) > 80:
            job["logs"].pop(0)

    if level == "ERROR":
        logger.error(formatted)
    elif level == "WARNING":
        logger.warning(formatted)
    else:
        logger.info(formatted)

async def handle_health(request: web.Request) -> web.Response:
    """Lightweight keep-alive & health check endpoint for UptimeRobot/cron-job."""
    return web.json_response({"status": "ok", "service": "shorts-studio", "timestamp": time.time()})

async def handle_index(request: web.Request) -> web.FileResponse:
    """Serves the Telegram Mini App entry point with cache busting headers."""
    return web.FileResponse(
        config.WEBAPP_DIR / "index.html",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )

async def handle_presets(request: web.Request) -> web.Response:
    """Returns available presets and voice styles."""
    return web.json_response(config.PRESETS)

async def handle_color_grades(request: web.Request) -> web.Response:
    """Returns curated cinematic color grade profiles."""
    return web.json_response(config.COLOR_GRADES)

async def handle_inspect(request: web.Request) -> web.Response:
    """Probes a social video URL for title and open licensing."""
    url = request.query.get("url", "")
    if not url:
        return web.json_response({"ok": False, "reason": "No URL provided"}, status=400)
    info = await asyncio.to_thread(ingest.probe_source, url)
    return web.json_response({
        "ok": info.ok,
        "title": info.title,
        "license": info.license,
        "creator": info.creator,
        "duration": info.duration,
        "reason": info.reason
    })

async def handle_upload(request: web.Request) -> web.Response:
    """
    Handles streaming large video uploads directly from the Mini App.
    Supports up to 500 MB (bypassing Telegram 20MB cloud bot limit).
    """
    reader = await request.multipart()
    job_id = uuid.uuid4().hex[:8]
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    video_path = job_dir / "source.mp4"

    field = await reader.next()
    if not field or field.name != "video":
        return web.json_response({"error": "No video field in multipart form"}, status=400)

    # Stream file to disk in chunks
    with open(video_path, "wb") as f:
        while True:
            chunk = await field.read_chunk(size=1024 * 1024)  # 1MB chunks
            if not chunk:
                break
            f.write(chunk)

    JOBS[job_id] = {
        "id": job_id,
        "status": "uploaded",
        "step": "ready",
        "created_at": time.time(),
        "video_path": video_path,
        "title": field.filename or "Uploaded Video",
        "source_type": "file"
    }

    logger.info(f"Received direct Mini App upload: {video_path} ({video_path.stat().st_size} bytes)")
    return web.json_response({"job_id": job_id, "status": "uploaded"})

async def handle_process_link(request: web.Request) -> web.Response:
    """Initializes job from an external video URL."""
    data = await request.json()
    url = data.get("url", "").strip()
    if not url:
        return web.json_response({"error": "URL required"}, status=400)

    job_id = uuid.uuid4().hex[:8]
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    JOBS[job_id] = {
        "id": job_id,
        "status": "queued",
        "step": "ingest",
        "created_at": time.time(),
        "url": url,
        "job_dir": job_dir,
        "source_type": "url"
    }
    return web.json_response({"job_id": job_id, "status": "queued"})

async def execute_pipeline(job_id: str, preset_key: str, start: int, end: int, note: str, watermark: str,
                           custom_movie_title: str = "", custom_music_track: str = "", outro_cta: str = "comment_for_title",
                           color_grade: str = "capcut_viral", watermark_pos: str = "top",
                           video_format: str = "short", framing: str = "blur",
                           audio_mode: str = "outro_hook",
                           watermark_style: str = "wide_torso",
                           caption_style: str = "frosted_box",
                           telegram_user_id: int = None, post_id: int = 0):
    """Executes the complete video generation pipeline (Shorts or Long-Form up to 60 mins)."""
    job = JOBS.get(job_id)
    if not job:
        return

    job_dir = config.WORK_DIR / job_id
    meta_dict = {}
    try:
        # Step 1: Ingestion (if URL)
        if job.get("source_type") == "url":
            job["step"] = "downloading"
            source_url = job["url"]
            log_event(job_id, f"Initiating ingestion for URL: {source_url[:65]}")
            clip_path, meta_dict = await asyncio.to_thread(
                ingest.download_clip,
                source_url,
                job_dir,
                start=start,
                end=end,
                log_fn=lambda m: log_event(job_id, m)
            )
            job["video_path"] = clip_path
            job["title"] = meta_dict.get("title") or clip_path.stem
            log_event(job_id, f"Ingested media '{job['title']}' ({clip_path.stat().st_size / (1024*1024):.1f} MB)")
        else:
            clip_path = job["video_path"]
            meta_dict = {"title": job.get("title", "")}
            log_event(job_id, f"Processing direct upload: {clip_path.name}")

        # Calculate duration
        log_event(job_id, "Probing video stream properties (resolution, fps, audio)...")
        dur_info = await asyncio.to_thread(render.probe_video_stream, clip_path)
        max_limit = config.MAX_LONG_DURATION if video_format == "long" else config.MAX_SHORT_DURATION
        effective_dur = min(max(dur_info["duration"], 10.0), max_limit)
        log_event(job_id, f"Stream probed: duration={effective_dur:.1f}s, format={dur_info.get('width')}x{dur_info.get('height')}, has_audio={dur_info.get('has_audio')}")

        # Step 2: AI Script generation with Multimodal Vision & Movie Identification
        job["step"] = "script"
        script_data = None
        preset = config.PRESETS.get(preset_key, config.PRESETS["recap"])

        if preset_key != "quick_transform":
            log_event(job_id, f"Gemini Vision analyzing keyframes ({preset['title']})...")
            script_seconds = min(effective_dur, 55.0) if video_format == "long" else effective_dur
            script_data = await asyncio.to_thread(
                script.generate_script,
                title=job.get("title", "Video Clip"),
                mode=preset_key,
                note=note,
                seconds=script_seconds,
                video_path=clip_path,
                job_dir=job_dir,
                custom_movie_title=custom_movie_title,
                custom_music_track=custom_music_track,
                outro_cta=outro_cta,
                source_meta=meta_dict
            )
            raw_title = script_data["title"]
            if video_format == "long":
                raw_title = raw_title.replace("#Shorts", "").strip()
            job["title"] = raw_title
            job["movie_title"] = script_data.get("movie_title", "")
            job["topic_title"] = script_data.get("topic_title", job["movie_title"])
            job["content_type"] = script_data.get("content_type", "gist" if preset_key == "gist" else "movie")
            job["music_track"] = script_data.get("music_track", "")
            job["narration"] = script_data["narration"]
            job["description"] = script_data["description"]
            job["hashtags"] = script_data["hashtags"]
            log_event(job_id, f"Script generated: Title='{job['title'][:45]}...', Narration length={len(job['narration'])} chars")
        else:
            final_movie = custom_movie_title or job.get("title", "Transformed Video")
            final_music = custom_music_track or "Original Audio"
            default_tags = ["gist", "entertainment", "viral"] if preset_key == "gist" else ["edit", "cinema", "movie", "viral"]
            if video_format == "short":
                default_tags.append("Shorts")
            suffix = " #Shorts" if video_format == "short" else ""
            job["title"] = f"{final_movie}{suffix}"
            job["movie_title"] = final_movie
            job["topic_title"] = final_movie
            job["content_type"] = "gist" if preset_key == "gist" else "movie"
            job["music_track"] = final_music
            job["narration"] = ""
            job["description"] = script.format_viral_description(final_movie, final_music, default_tags, content_type=job["content_type"])
            job["hashtags"] = default_tags
            log_event(job_id, f"Quick Polish mode active: Title='{job['title']}'")

        # Step 3: Neural Voiceover & ASS Karaoke Captions (Audio Mode Aware)
        voice_file = None
        ass_file = None
        voice_delay_sec = 0.0

        if audio_mode == "original_only" or preset_key == "quick_transform":
            job["step"] = "tts_skipped"
            voice_file = None
            ass_path = job_dir / "watermark.ass"
            captions.write_karaoke_ass([], ass_path, watermark=watermark or config.DEFAULT_WATERMARK, caption_style=caption_style)
            ass_file = "watermark.ass"
            voice_delay_sec = 0.0
            log_event(job_id, "Original audio mode: skipping AI voiceover.")

        elif audio_mode == "outro_hook":
            job["step"] = "tts"
            voice = preset.get("voice", config.DEFAULT_VOICE)
            voice_path = job_dir / "voice.mp3"
            ass_path = job_dir / "cap.ass"

            if preset_key == "gist":
                outro_text = "Follow and like for more daily celebrity gist and entertainment updates!"
            elif outro_cta == "comment_for_title":
                outro_text = "Follow, like and comment for the movie title and more videos!"
            elif outro_cta == "part_2":
                outro_text = "Follow, like and comment for part 2 and more videos!"
            else:
                outro_text = "Follow, like and comment for more daily videos!"

            log_event(job_id, f"Synthesizing outro hook voiceover with {voice}...")
            words = await tts.synthesize_voiceover(outro_text, voice, voice_path)
            voice_info = await asyncio.to_thread(render.probe_video_stream, voice_path)
            voice_dur = voice_info.get("duration", 3.2)
            voice_delay_sec = max(0.0, effective_dur - voice_dur - 0.3)

            captions.write_karaoke_ass(words, ass_path, watermark=watermark or config.DEFAULT_WATERMARK, time_offset=voice_delay_sec, caption_style=caption_style)
            voice_file = "voice.mp3"
            ass_file = "cap.ass"
            log_event(job_id, f"Outro voiceover synthesized: duration={voice_dur:.1f}s, offset={voice_delay_sec:.1f}s")

        else:
            job["step"] = "tts"
            voice = preset.get("voice", config.DEFAULT_VOICE)
            voice_path = job_dir / "voice.mp3"
            ass_path = job_dir / "cap.ass"

            narration_text = (script_data.get("narration") if script_data else "") or "Enjoy this incredible scene."
            log_event(job_id, f"Synthesizing full voiceover with {voice}...")
            words = await tts.synthesize_voiceover(narration_text, voice, voice_path)
            captions.write_karaoke_ass(words, ass_path, watermark=watermark or config.DEFAULT_WATERMARK, time_offset=0.0, caption_style=caption_style)
            voice_file = "voice.mp3"
            ass_file = "cap.ass"
            voice_delay_sec = 0.0
            log_event(job_id, "Full voiceover synthesized & subtitles generated.")

        # Step 4: High-Speed FFmpeg Render (CPU Concurrency Controlled)
        job["step"] = "render"
        job["render_pct"] = 0
        out_filename = "short.mp4" if video_format == "short" else "video.mp4"
        log_event(job_id, f"Starting FFmpeg render ({video_format}, grade: {color_grade}, audio: {audio_mode})...")

        def on_render_progress(pct: int, cur: float, tot: float, fps: float):
            job["render_pct"] = pct
            now = time.time()
            last_t = job.get("_last_render_log", 0)
            if now - last_t >= 1.5 or pct >= 100:
                job["_last_render_log"] = now
                fps_info = f" • {fps:.0f} fps" if fps > 0 else ""
                log_event(job_id, f"FFmpeg render: {cur:.1f}s / {tot:.1f}s ({pct}%){fps_info}")

        async with RENDER_SEMAPHORE:
            out_path = await asyncio.to_thread(
                render.render_short,
                job_dir=job_dir,
                clip_filename=clip_path.name,
                voice_filename=voice_file,
                subtitles_filename=ass_file,
                out_filename=out_filename,
                mode=preset_key,
                color_grade=color_grade,
                watermark_pos=watermark_pos,
                video_format=video_format,
                framing=framing,
                audio_mode=audio_mode,
                voice_delay_sec=voice_delay_sec,
                watermark_style=watermark_style,
                progress_fn=on_render_progress
            )

        job["render_pct"] = 100
        job["status"] = "success"
        job["step"] = "complete"
        job["output_video"] = out_path
        job["video_url"] = f"/api/video/{job_id}"
        log_event(job_id, f"Render finished successfully! Output size: {out_path.stat().st_size / (1024*1024):.1f} MB")

        # Archive video note into Obsidian Content Vault (status is queued until uploaded to YouTube)
        try:
            from pipeline import obsidian_sync
            obsidian_sync.save_short_to_obsidian(job, status="queued", identifier=job_id)
        except Exception as obs_err:
            logger.debug(f"Obsidian sync notice: {obs_err}")

        # Auto-publish to YouTube if requested
        if job.get("auto_upload"):
            log_event(job_id, "Auto-publish active: Uploading rendered video to YouTube Shorts...")
            try:
                from pipeline import upload, db, obsidian_sync
                privacy = db.get_setting("youtube_privacy", config.YOUTUBE_PRIVACY or "private")
                up_res = await asyncio.to_thread(
                    upload.upload_short,
                    video_path=out_path,
                    title=job.get("title", "Viral Short #Shorts"),
                    description=job.get("description", "#Shorts #Viral"),
                    tags=job.get("hashtags", ["Shorts", "Viral"]),
                    privacy=privacy
                )
                if up_res.get("status") == "success":
                    job["youtube_url"] = up_res.get("video_url")
                    log_event(job_id, f"Auto-published successfully: {up_res.get('video_url')}")
                    obsidian_sync.promote_short_to_published(
                        identifier=job_id,
                        title=job.get("title"),
                        video_meta={
                            "title": job.get("title"),
                            "youtube_url": up_res.get("video_url"),
                            "description": job.get("description"),
                            "hashtags": job.get("hashtags")
                        }
                    )
                else:
                    log_event(job_id, f"Auto-publish notice: {up_res.get('message')}", level="WARNING")
            except Exception as up_err:
                log_event(job_id, f"Auto-publish error: {up_err}", level="WARNING")

        # Update database record if this job is tracked in processed_posts
        if post_id:
            try:
                from pipeline import db
                db.update_post(
                    post_id,
                    rendered_video_path=str(out_path),
                    seo_title=job.get("title"),
                    seo_desc=job.get("description"),
                    seo_tags=job.get("hashtags", []),
                    status="published" if job.get("auto_upload") else "pending_approval"
                )
            except Exception as pe:
                logger.debug(f"Could not update post {post_id}: {pe}")

        # Deliver directly to user in Telegram asynchronously (non-blocking so WebApp UI unlocks immediately)
        eff_tg_user = telegram_user_id or (int(config.TELEGRAM_CHAT_ID) if getattr(config, 'TELEGRAM_CHAT_ID', '') and str(config.TELEGRAM_CHAT_ID).isdigit() else None)
        if eff_tg_user and config.TELEGRAM_BOT_TOKEN:
            async def _deliver_to_telegram():
                try:
                    from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
                    t_bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
                    label = "🔥 **Topic / Gist**" if job.get("content_type") == "gist" else "🍿 **Movie**"
                    
                    kb = None
                    if not job.get("auto_upload") and post_id:
                        cap = (
                            f"🎬 **[APPROVAL REQUIRED] New Video Ready!**\n\n"
                            f"✨ **Title**: {job.get('title', 'Video')}\n"
                            f"📝 **Description**:\n_{job.get('description', '')[:250]}..._\n\n"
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
                    else:
                        cap = (
                            f"🎉 **Your Video is Ready!**\n\n"
                            f"🎬 **Title**: {job.get('title', 'Video')}\n"
                            f"{label}: {job.get('movie_title', 'Auto-Detected')}\n"
                            f"🎵 **Music**: {job.get('music_track', 'Original Audio')}\n"
                        )

                    with open(out_path, "rb") as vf:
                        await t_bot.send_video(
                            chat_id=eff_tg_user,
                            video=vf,
                            caption=cap[:1024],
                            reply_markup=kb,
                            supports_streaming=True
                        )
                    log_event(job_id, f"Video delivered directly to Telegram user {eff_tg_user}")
                except Exception as e:
                    log_event(job_id, f"Notice: Could not deliver video to Telegram user {eff_tg_user}: {e}", level="WARNING")

            asyncio.create_task(_deliver_to_telegram())

        # Dispatch Webhook Callback & n8n event
        callback_payload = {
            "status": "success",
            "job_id": job_id,
            "video_url": f"{config.WEBAPP_URL}/api/video/{job_id}" if config.WEBAPP_URL else f"/api/video/{job_id}",
            "youtube_url": job.get("youtube_url", ""),
            "title": job.get("title"),
            "narration": job.get("narration"),
            "description": job.get("description"),
            "hashtags": job.get("hashtags", [])
        }
        callback_url = job.get("callback_url")
        if callback_url:
            try:
                from pipeline import n8n_client
                asyncio.create_task(n8n_client.send_callback(callback_url, callback_payload))
            except Exception as cb_err:
                logger.debug(f"Webhook callback trigger notice: {cb_err}")

        try:
            from pipeline import n8n_client
            asyncio.create_task(n8n_client.dispatch_event("video.rendered", callback_payload))
        except Exception:
            pass

    except Exception as e:
        log_event(job_id, f"Pipeline Error: {e}", level="ERROR")
        logger.exception(f"Job {job_id} pipeline execution failed: {e}")
        job["status"] = "error"
        job["error"] = str(e)
        callback_url = job.get("callback_url")
        if callback_url:
            try:
                from pipeline import n8n_client
                asyncio.create_task(n8n_client.send_callback(callback_url, {
                    "status": "error",
                    "job_id": job_id,
                    "error": str(e)
                }))
            except Exception:
                pass

async def handle_process(request: web.Request) -> web.Response:
    """Triggers pipeline processing for an active job."""
    data = await request.json()
    job_id = data.get("job_id")
    preset = data.get("preset", "recap")
    start = data.get("start", 0)
    end = data.get("end", 30)
    note = data.get("note", "")
    watermark = data.get("watermark", config.DEFAULT_WATERMARK)
    custom_movie_title = data.get("custom_movie_title", "").strip()
    custom_music_track = data.get("custom_music_track", "").strip()
    outro_cta = data.get("outro_cta", "comment_for_title")
    color_grade = data.get("color_grade", "capcut_viral")
    watermark_pos = data.get("watermark_pos", "top")
    video_format = data.get("video_format", "short")
    framing = data.get("framing", "blur")
    audio_mode = data.get("audio_mode", "outro_hook")
    watermark_style = data.get("watermark_style", "wide_torso")
    caption_style = data.get("caption_style", "frosted_box")
    telegram_user_id = data.get("telegram_user_id")
    is_full = data.get("is_full", False)

    if video_format == "long" and is_full:
        start = None
        end = None

    if not job_id or job_id not in JOBS:
        return web.json_response({"error": "Invalid or expired job_id"}, status=404)

    asyncio.create_task(execute_pipeline(
        job_id, preset, start, end, note, watermark,
        custom_movie_title=custom_movie_title,
        custom_music_track=custom_music_track,
        outro_cta=outro_cta,
        color_grade=color_grade,
        watermark_pos=watermark_pos,
        video_format=video_format,
        framing=framing,
        audio_mode=audio_mode,
        watermark_style=watermark_style,
        caption_style=caption_style,
        telegram_user_id=telegram_user_id
    ))
    return web.json_response({"status": "processing", "job_id": job_id})

async def handle_status(request: web.Request) -> web.Response:
    """Returns real-time progress and logs for polling."""
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job:
        return web.json_response({"status": "not_found"}, status=404)

    logs = job.get("logs", [])
    return web.json_response({
        "job_id": job_id,
        "status": job.get("status"),
        "step": job.get("step"),
        "render_pct": job.get("render_pct", 0),
        "error": job.get("error"),
        "logs": logs,
        "last_log": logs[-1] if logs else "",
        "video_url": job.get("video_url"),
        "title": job.get("title"),
        "movie_title": job.get("movie_title", ""),
        "topic_title": job.get("topic_title", job.get("movie_title", "")),
        "content_type": job.get("content_type", "gist"),
        "music_track": job.get("music_track", ""),
        "narration": job.get("narration"),
        "description": job.get("description"),
        "hashtags": job.get("hashtags", [])
    })

async def handle_logs(request: web.Request) -> web.Response:
    """Returns global system logs or job-specific logs."""
    job_id = request.match_info.get("job_id") or request.query.get("job_id")
    if job_id and job_id in JOBS:
        return web.json_response({
            "job_id": job_id,
            "status": JOBS[job_id].get("status"),
            "step": JOBS[job_id].get("step"),
            "logs": JOBS[job_id].get("logs", [])
        })
    return web.json_response({
        "total_events": len(SYSTEM_LOGS),
        "logs": SYSTEM_LOGS[-100:]
    })

async def handle_video(request: web.Request) -> web.FileResponse:
    """Streams rendered video file with support for browser seeking."""
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job or "output_video" not in job or not job["output_video"].exists():
        return web.Response(text="Video not found", status=404)

    return web.FileResponse(
        job["output_video"],
        headers={
            "Content-Type": "video/mp4",
            "Content-Disposition": f'inline; filename="short_{job_id}.mp4"'
        }
    )

async def handle_youtube_upload(request: web.Request) -> web.Response:
    """Uploads finished job video directly to YouTube."""
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job or "output_video" not in job:
        return web.json_response({"status": "error", "message": "Video not ready"}, status=400)

    from pipeline import db
    privacy = db.get_setting("youtube_privacy", config.YOUTUBE_PRIVACY or "private")

    res = await asyncio.to_thread(
        upload.upload_short,
        video_path=job["output_video"],
        title=job.get("title", "Viral Short #Shorts"),
        description=job.get("description", "#Shorts #Viral"),
        tags=job.get("hashtags", ["Shorts", "Viral"]),
        privacy=privacy
    )

    if res.get("status") == "success":
        job["youtube_url"] = res.get("video_url")
        # Promote Obsidian note to Published
        try:
            from pipeline import obsidian_sync
            obsidian_sync.promote_short_to_published(
                identifier=job_id,
                title=job.get("title"),
                video_meta={
                    "title": job.get("title"),
                    "youtube_url": res.get("video_url"),
                    "description": job.get("description"),
                    "hashtags": job.get("hashtags", [])
                }
            )
        except Exception as obs_e:
            logger.debug(f"Obsidian sync notice: {obs_e}")

        # Dispatch n8n event for multi-platform distribution
        try:
            from pipeline import n8n_client
            asyncio.create_task(n8n_client.dispatch_event("video.published", {
                "job_id": job_id,
                "title": job.get("title"),
                "youtube_url": res.get("video_url"),
                "privacy": res.get("privacy", privacy)
            }))
        except Exception:
            pass

    return web.json_response(res)

# ==================== Cookies & Session Auth Endpoints ====================

def _parse_cookies_info():
    if not config.COOKIES_FILE.exists():
        return {"loaded": False}
    try:
        stat = config.COOKIES_FILE.stat()
        text = config.COOKIES_FILE.read_text(encoding="utf-8", errors="ignore")
        lines = text.splitlines()
        domains = set()
        for l in lines:
            l = l.strip()
            if l and not l.startswith("#"):
                parts = l.split("\t")
                if parts and parts[0]:
                    domains.add(parts[0])
            elif l.startswith("#HttpOnly_"):
                parts = l[10:].split("\t")
                if parts and parts[0]:
                    domains.add(parts[0])

        social_found = []
        for d in domains:
            dl = d.lower()
            if "tiktok" in dl and "TikTok" not in social_found:
                social_found.append("TikTok")
            elif ("twitter" in dl or "x.com" in dl) and "Twitter/X" not in social_found:
                social_found.append("Twitter/X")
            elif "instagram" in dl and "Instagram" not in social_found:
                social_found.append("Instagram")
            elif "youtube" in dl and "YouTube" not in social_found:
                social_found.append("YouTube")

        return {
            "loaded": True,
            "size_bytes": stat.st_size,
            "size_kb": round(stat.st_size / 1024, 1),
            "lines_count": len(lines),
            "domain_count": len(domains),
            "social_platforms": social_found,
            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
        }
    except Exception as e:
        logger.error(f"Error parsing cookies: {e}")
        return {"loaded": True, "error": str(e)}

async def handle_cookies_get(request: web.Request) -> web.Response:
    return web.json_response(_parse_cookies_info())

async def handle_cookies_post(request: web.Request) -> web.Response:
    content = ""
    if request.content_type.startswith("multipart/form-data"):
        reader = await request.multipart()
        field = await reader.next()
        if field and field.name in ["file", "cookies_file"]:
            raw_bytes = await field.read()
            content = raw_bytes.decode("utf-8", errors="ignore")
    else:
        try:
            data = await request.json()
            content = data.get("content", "")
        except Exception:
            raw = await request.read()
            content = raw.decode("utf-8", errors="ignore")

    content = content.strip()
    if not content:
        return web.json_response({"error": "Empty cookies file or content"}, status=400)

    try:
        config.COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.COOKIES_FILE.write_text(content, encoding="utf-8")
        info = _parse_cookies_info()
        logger.info(f"🍪 Saved cookies.txt ({info.get('lines_count', 0)} lines, platforms: {info.get('social_platforms')})")
        return web.json_response({"status": "ok", "message": "Cookies saved successfully", "info": info})
    except Exception as e:
        logger.error(f"Failed to save cookies.txt: {e}")
        return web.json_response({"error": f"Failed to save cookies: {str(e)}"}, status=500)

async def handle_cookies_delete(request: web.Request) -> web.Response:
    if config.COOKIES_FILE.exists():
        try:
            config.COOKIES_FILE.unlink(missing_ok=True)
            logger.info("🍪 Removed cookies.txt")
            return web.json_response({"status": "ok", "message": "cookies.txt removed"})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)
    return web.json_response({"status": "ok", "message": "No cookies file present"})

async def handle_cookies_download(request: web.Request) -> web.Response:
    if not config.COOKIES_FILE.exists():
        return web.Response(text="No cookies file uploaded", status=404)
    return web.FileResponse(config.COOKIES_FILE, headers={"Content-Disposition": 'attachment; filename="cookies.txt"'})

# ==================== YouTube Channel OAuth Token Endpoints ====================

def _parse_youtube_token_info() -> dict:
    if not config.YOUTUBE_TOKEN_FILE.exists():
        env_tok = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
        if env_tok:
            try:
                data = json.loads(env_tok)
                client_id = data.get("client_id", "")
                masked = (client_id[:12] + "..." + client_id[-10:]) if len(client_id) > 25 else client_id
                return {
                    "authorized": True,
                    "source": "environment",
                    "client_id": masked,
                    "expiry": data.get("expiry"),
                    "has_refresh_token": bool(data.get("refresh_token")),
                    "modified": "Via Render Environment"
                }
            except Exception:
                pass
        return {"authorized": False}
    try:
        stat = config.YOUTUBE_TOKEN_FILE.stat()
        text = config.YOUTUBE_TOKEN_FILE.read_text(encoding="utf-8", errors="ignore")
        data = json.loads(text)
        client_id = data.get("client_id", "")
        masked = (client_id[:12] + "..." + client_id[-10:]) if len(client_id) > 25 else client_id
        return {
            "authorized": True,
            "source": "file",
            "client_id": masked,
            "expiry": data.get("expiry"),
            "has_refresh_token": bool(data.get("refresh_token")),
            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
        }
    except Exception as e:
        logger.error(f"Error parsing youtube_token.json: {e}")
        return {"authorized": False, "error": str(e)}

async def handle_youtube_token_get(request: web.Request) -> web.Response:
    return web.json_response(_parse_youtube_token_info())

async def handle_youtube_token_post(request: web.Request) -> web.Response:
    content = ""
    if request.content_type.startswith("multipart/form-data"):
        reader = await request.multipart()
        field = await reader.next()
        if field:
            raw_bytes = await field.read()
            content = raw_bytes.decode("utf-8", errors="ignore")
    else:
        try:
            data = await request.json()
            content = data.get("content", "")
        except Exception:
            raw = await request.read()
            content = raw.decode("utf-8", errors="ignore")

    content = content.strip()
    if not content:
        return web.json_response({"error": "Empty YouTube token content"}, status=400)

    try:
        token_dict = json.loads(content)
        if not ("token" in token_dict or "refresh_token" in token_dict):
            return web.json_response({"error": "Invalid format: missing token or refresh_token keys in JSON"}, status=400)

        config.YOUTUBE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.YOUTUBE_TOKEN_FILE.write_text(json.dumps(token_dict, indent=2), encoding="utf-8")
        info = _parse_youtube_token_info()
        logger.info(f"🔴 Successfully saved youtube_token.json (Client ID: {info.get('client_id')})")
        return web.json_response({"status": "ok", "message": "YouTube token saved successfully", "info": info})
    except Exception as e:
        logger.error(f"Failed to save youtube_token.json: {e}")
        return web.json_response({"error": f"Failed to save YouTube token: {str(e)}"}, status=500)

async def handle_youtube_token_delete(request: web.Request) -> web.Response:
    if config.YOUTUBE_TOKEN_FILE.exists():
        try:
            config.YOUTUBE_TOKEN_FILE.unlink(missing_ok=True)
            logger.info("🔴 Removed youtube_token.json")
            return web.json_response({"status": "ok", "message": "youtube_token.json removed"})
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)
    return web.json_response({"status": "ok", "message": "No youtube_token.json file present"})

YOUTUBE_OAUTH_STATES = {}

def _load_youtube_client_config() -> tuple[dict | None, str]:
    """Loads Google OAuth client_secret.json (or YOUTUBE_CLIENT_SECRET_JSON env) and returns (config_dict, client_type)."""
    raw = ""
    if config.YOUTUBE_CLIENT_SECRET_FILE.exists():
        raw = config.YOUTUBE_CLIENT_SECRET_FILE.read_text(encoding="utf-8", errors="ignore").strip()
    elif os.getenv("YOUTUBE_CLIENT_SECRET_JSON", "").strip():
        raw = os.getenv("YOUTUBE_CLIENT_SECRET_JSON", "").strip()
    if not raw:
        return None, ""
    try:
        cfg = json.loads(raw)
        if "web" in cfg:
            return cfg, "web"
        if "installed" in cfg:
            return cfg, "installed"
        return cfg, "unknown"
    except Exception as e:
        logger.error(f"Invalid client_secret.json: {e}")
        return None, ""

async def handle_youtube_oauth_start(request: web.Request) -> web.Response:
    """Starts a browser-based Google OAuth2 flow for YouTube channel re-authentication."""
    from google_auth_oauthlib.flow import Flow

    client_cfg, client_type = _load_youtube_client_config()
    if not client_cfg:
        return web.json_response({
            "error": "Missing client_secret.json. Set YOUTUBE_CLIENT_SECRET_JSON in Render environment variables or add client_secret.json to the project root."
        }, status=400)

    # Clean up stale OAuth states older than 15 minutes
    now = time.time()
    for k in [k for k, v in YOUTUBE_OAUTH_STATES.items() if now - v.get("created_at", 0) > 900]:
        YOUTUBE_OAUTH_STATES.pop(k, None)

    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    callback_url = f"{proto}://{request.host}/api/youtube/oauth/callback"
    req_mode = request.query.get("mode", "auto").lower()

    if req_mode == "web" or (req_mode == "auto" and client_type == "web"):
        redirect_uri = callback_url
        effective_mode = "web"
    else:
        # Desktop ("installed") Google OAuth clients always allow http://localhost without Cloud Console edits
        redirect_uri = "http://localhost"
        effective_mode = "manual"

    try:
        flow = Flow.from_client_config(
            client_cfg,
            scopes=upload.SCOPES,
            redirect_uri=redirect_uri
        )
        auth_url, state = flow.authorization_url(
            access_type="offline",
            prompt="consent",
            include_granted_scopes="true"
        )
        YOUTUBE_OAUTH_STATES[state] = {
            "redirect_uri": redirect_uri,
            "code_verifier": getattr(flow, "code_verifier", None),
            "created_at": now
        }
        return web.json_response({
            "status": "ok",
            "auth_url": auth_url,
            "state": state,
            "mode": effective_mode,
            "client_type": client_type,
            "callback_url": callback_url
        })
    except Exception as e:
        logger.error(f"Failed to start YouTube OAuth flow: {e}")
        return web.json_response({"error": f"Could not initialize Google OAuth: {str(e)}"}, status=500)

async def handle_youtube_oauth_callback(request: web.Request) -> web.Response:
    """Handles 1-click Google OAuth2 redirect callback and saves fresh youtube_token.json."""
    from google_auth_oauthlib.flow import Flow

    error = request.query.get("error")
    if error:
        return web.Response(
            text=f"<html><body style='font-family:sans-serif;background:#0f172a;color:#f8fafc;padding:40px;text-align:center;'><h2>❌ YouTube Authorization Canceled</h2><p>{error}</p><a href='/' style='color:#38bdf8;'>Return to Studio</a></body></html>",
            content_type="text/html",
            status=400
        )

    code = request.query.get("code", "").strip()
    state = request.query.get("state", "").strip()
    if not code:
        return web.Response(text="Missing authorization code.", status=400)

    client_cfg, _ = _load_youtube_client_config()
    if not client_cfg:
        return web.Response(text="Server missing client_secret.json.", status=500)

    state_info = YOUTUBE_OAUTH_STATES.pop(state, None) or {}
    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    redirect_uri = state_info.get("redirect_uri") or f"{proto}://{request.host}/api/youtube/oauth/callback"

    try:
        flow = Flow.from_client_config(
            client_cfg,
            scopes=upload.SCOPES,
            redirect_uri=redirect_uri
        )
        if state_info.get("code_verifier"):
            flow.code_verifier = state_info["code_verifier"]
        await asyncio.to_thread(flow.fetch_token, code=code)
        creds = flow.credentials
        config.YOUTUBE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.YOUTUBE_TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        logger.info("🔴 YouTube OAuth re-authenticated successfully via Web callback!")
        html = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>YouTube Connected</title></head>
<body style="font-family:system-ui,sans-serif;background:#0b1120;color:#f8fafc;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;">
  <div style="background:#1e293b;border:1px solid rgba(34,197,94,0.4);border-radius:14px;padding:32px;max-width:440px;text-align:center;">
    <div style="font-size:2.4rem;margin-bottom:10px;">🎉</div>
    <h2 style="margin:0 0 10px;color:#4ade80;">YouTube Channel Connected!</h2>
    <p style="color:#cbd5e1;font-size:0.92rem;line-height:1.5;">Your fresh OAuth token has been saved. You can now publish videos directly without touching the terminal.</p>
    <a href="/" style="display:inline-block;margin-top:16px;padding:10px 22px;background:#dc2626;color:#fff;text-decoration:none;border-radius:8px;font-weight:600;">Return to Studio</a>
  </div>
  <script>
    if (window.opener) {
      try { window.opener.postMessage({ type: 'yt-oauth-success' }, '*'); } catch (e) {}
      setTimeout(() => window.close(), 1500);
    }
  </script>
</body></html>"""
        return web.Response(text=html, content_type="text/html")
    except Exception as e:
        logger.error(f"YouTube OAuth callback exchange failed: {e}")
        return web.Response(
            text=f"<html><body style='font-family:sans-serif;background:#0f172a;color:#f8fafc;padding:40px;text-align:center;'><h2>❌ Authorization Exchange Failed</h2><p>{str(e)}</p><a href='/' style='color:#38bdf8;'>Return to Studio</a></body></html>",
            content_type="text/html",
            status=500
        )

async def handle_youtube_oauth_exchange(request: web.Request) -> web.Response:
    """Exchanges a pasted localhost redirect URL or authorization code for a fresh youtube_token.json."""
    from urllib.parse import urlparse, parse_qs
    from google_auth_oauthlib.flow import Flow

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)

    raw_input = (data.get("redirect_url_or_code") or "").strip()
    state = (data.get("state") or "").strip()
    if not raw_input:
        return web.json_response({"error": "Please paste the redirect URL (http://localhost/?code=...) or authorization code."}, status=400)

    code = raw_input
    if "code=" in raw_input:
        parsed = urlparse(raw_input)
        qs = parse_qs(parsed.query)
        code = (qs.get("code") or [""])[0].strip()
        if not state and qs.get("state"):
            state = qs["state"][0].strip()

    if not code:
        return web.json_response({"error": "Could not find 'code=' in the pasted URL."}, status=400)

    client_cfg, _ = _load_youtube_client_config()
    if not client_cfg:
        return web.json_response({"error": "Server is missing client_secret.json."}, status=400)

    state_info = YOUTUBE_OAUTH_STATES.pop(state, None) or {}
    redirect_uri = state_info.get("redirect_uri") or "http://localhost"

    try:
        flow = Flow.from_client_config(
            client_cfg,
            scopes=upload.SCOPES,
            redirect_uri=redirect_uri
        )
        if state_info.get("code_verifier"):
            flow.code_verifier = state_info["code_verifier"]
        await asyncio.to_thread(flow.fetch_token, code=code)
        creds = flow.credentials
        token_json_str = creds.to_json()
        config.YOUTUBE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        config.YOUTUBE_TOKEN_FILE.write_text(token_json_str, encoding="utf-8")
        info = _parse_youtube_token_info()
        logger.info("🔴 YouTube OAuth re-authenticated successfully via WebApp code exchange!")
        return web.json_response({
            "status": "ok",
            "message": "YouTube channel re-authenticated successfully!",
            "info": info,
            "token_json": token_json_str
        })
    except Exception as e:
        logger.error(f"YouTube OAuth code exchange failed: {e}")
        return web.json_response({"error": f"Token exchange failed: {str(e)}"}, status=400)

async def handle_youtube_token_raw(request: web.Request) -> web.Response:
    """Returns raw youtube_token.json so user can copy it into Render YOUTUBE_TOKEN_JSON env var."""
    if config.YOUTUBE_TOKEN_FILE.exists():
        return web.json_response({"status": "ok", "token_json": config.YOUTUBE_TOKEN_FILE.read_text(encoding="utf-8")})
    env_tok = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
    if env_tok:
        return web.json_response({"status": "ok", "token_json": env_tok})
    return web.json_response({"error": "No YouTube token saved"}, status=404)

# ==================== Social Monitor & Approval Endpoints ====================

async def handle_monitor_settings_get(request: web.Request) -> web.Response:
    from pipeline import db
    return web.json_response(db.get_all_settings())

async def handle_monitor_settings_post(request: web.Request) -> web.Response:
    from pipeline import db
    data = await request.json()
    for k, v in data.items():
        db.set_setting(k, str(v))
    return web.json_response({"status": "ok", "settings": db.get_all_settings()})

async def handle_monitor_sources_get(request: web.Request) -> web.Response:
    from pipeline import db
    return web.json_response(db.list_sources())

async def handle_monitor_sources_post(request: web.Request) -> web.Response:
    from pipeline import db
    data = await request.json()
    platform = data.get("platform", "auto")
    target = data.get("handle_or_url", "").strip()
    name = data.get("name")
    preset = data.get("preset", "quick_transform")
    mode_override = data.get("mode_override")
    cadence_per_day = int(data.get("cadence_per_day", 0))
    sort_preference = data.get("sort_preference", "recent")
    playlist_group = data.get("playlist_group", "").strip()
    if not target:
        return web.json_response({"error": "handle_or_url is required"}, status=400)
    sid = db.add_source(
        platform, target, name=name, preset=preset,
        mode_override=mode_override, cadence_per_day=cadence_per_day,
        sort_preference=sort_preference, playlist_group=playlist_group
    )
    return web.json_response({"status": "ok", "source": db.get_source(sid)})

async def handle_monitor_source_delete(request: web.Request) -> web.Response:
    from pipeline import db
    sid = int(request.match_info["id"])
    ok = db.delete_source(sid)
    return web.json_response({"status": "ok" if ok else "error"})

async def handle_monitor_source_toggle(request: web.Request) -> web.Response:
    from pipeline import db
    sid = int(request.match_info["id"])
    db.toggle_source(sid)
    return web.json_response({"status": "ok", "source": db.get_source(sid)})

async def handle_monitor_check_now(request: web.Request) -> web.Response:
    from pipeline import watcher
    res = await watcher.check_all_monitored_sources()
    return web.json_response({"status": "ok", "result": res})

async def handle_monitor_pending(request: web.Request) -> web.Response:
    from pipeline import db
    return web.json_response(db.get_pending_posts())

async def handle_monitor_posts(request: web.Request) -> web.Response:
    from pipeline import db
    limit = int(request.query.get("limit", 30))
    return web.json_response(db.get_recent_posts(limit=limit))

async def handle_monitor_approve(request: web.Request) -> web.Response:
    from pipeline import db, upload
    post_id = int(request.match_info["id"])
    post = db.get_post(post_id)
    if not post:
        return web.json_response({"error": "Post not found"}, status=404)
    video_path_str = post.get("rendered_video_path")
    if not video_path_str or not Path(video_path_str).exists():
        return web.json_response({"error": "Rendered video file missing or expired"}, status=400)
    
    privacy = db.get_setting("youtube_privacy", config.YOUTUBE_PRIVACY or "private")
    res = await asyncio.to_thread(
        upload.upload_short,
        video_path=Path(video_path_str),
        title=post["seo_title"],
        description=post["seo_desc"],
        tags=post.get("seo_tags") or ["Shorts", "Viral"],
        privacy=privacy
    )
    if res.get("status") == "success":
        db.update_post(post_id, status="posted", youtube_video_id=res.get("video_id"), youtube_url=res.get("video_url"))
        # Promote Obsidian note from Queue to Published
        try:
            from pipeline import obsidian_sync
            obsidian_sync.promote_short_to_published(
                identifier=f"post_{post_id}",
                title=post.get("seo_title") or post.get("title"),
                video_meta={
                    "title": post["seo_title"],
                    "youtube_url": res.get("video_url"),
                    "source_url": post.get("source_url"),
                    "description": post["seo_desc"],
                    "hashtags": post.get("seo_tags") or []
                }
            )
        except Exception as obs_e:
            logger.debug(f"Obsidian sync notice: {obs_e}")

        # Dispatch n8n event
        try:
            from pipeline import n8n_client
            asyncio.create_task(n8n_client.dispatch_event("video.published", {
                "post_id": post_id,
                "title": post["seo_title"],
                "youtube_url": res.get("video_url"),
                "source_url": post.get("source_url"),
                "privacy": res.get("privacy", privacy)
            }))
        except Exception:
            pass

    return web.json_response(res)

async def handle_monitor_discard(request: web.Request) -> web.Response:
    from pipeline import db
    post_id = int(request.match_info["id"])
    post = db.get_post(post_id)
    if not post:
        return web.json_response({"error": "Post not found"}, status=404)
    db.update_post(post_id, status="discarded")
    if post.get("rendered_video_path"):
        try:
            Path(post["rendered_video_path"]).unlink(missing_ok=True)
        except Exception:
            pass

    # Move Obsidian note to Discarded
    try:
        from pipeline import obsidian_sync
        obsidian_sync.discard_short_note(
            identifier=f"post_{post_id}",
            title=post.get("seo_title") or (post.get("title") if post else "")
        )
    except Exception as obs_e:
        logger.debug(f"Obsidian discard notice: {obs_e}")

    # Dispatch n8n event
    try:
        from pipeline import n8n_client
        asyncio.create_task(n8n_client.dispatch_event("post.discarded", {
            "post_id": post_id,
            "title": post.get("seo_title") if post else ""
        }))
    except Exception:
        pass

    return web.json_response({"status": "ok"})

async def handle_monitor_inspect(request: web.Request) -> web.Response:
    """Inspects a social channel, series, or playlist catalog."""
    from pipeline import watcher
    try:
        data = await request.json()
    except Exception:
        data = {}
    url = data.get("url", "").strip() or request.query.get("url", "").strip()
    if not url:
        return web.json_response({"error": "url is required"}, status=400)
    limit = int(data.get("limit", 30))
    sort_by = data.get("sort_by", "recent")
    catalog = await asyncio.to_thread(watcher.inspect_source_catalog, url, limit=limit, sort_by=sort_by)
    return web.json_response(catalog)

async def handle_monitor_queue_selection(request: web.Request) -> web.Response:
    """Queues selected catalog items for approval or autopilot with cadence drip."""
    from pipeline import watcher
    data = await request.json()
    items = data.get("items", [])
    if not items:
        return web.json_response({"error": "items list is required"}, status=400)
    source_id = int(data.get("source_id", 0))
    mode = data.get("mode", "approval")
    preset = data.get("preset", "quick_transform")
    cadence_per_day = int(data.get("cadence_per_day", 0))
    start_now = bool(data.get("start_now", True))
    
    res = await watcher.queue_catalog_items(
        source_id=source_id,
        items=items,
        mode=mode,
        preset=preset,
        cadence_per_day=cadence_per_day,
        start_now=start_now
    )
    return web.json_response(res)

async def handle_monitor_source_cadence(request: web.Request) -> web.Response:
    """Updates drip cadence and sorting preference for a monitored source."""
    from pipeline import db
    sid = int(request.match_info["id"])
    data = await request.json()
    cadence = int(data.get("cadence_per_day", 0))
    sort_pref = data.get("sort_preference")
    group = data.get("playlist_group")
    ok = db.update_source_cadence(sid, cadence, sort_preference=sort_pref, playlist_group=group)
    return web.json_response({"status": "ok" if ok else "error", "source": db.get_source(sid)})

async def handle_monitor_scheduled_get(request: web.Request) -> web.Response:
    """Lists scheduled drip posts in the queue."""
    from pipeline import db
    sid = request.query.get("source_id")
    source_id = int(sid) if sid and sid.isdigit() else None
    return web.json_response(db.get_scheduled_queue(source_id=source_id))

async def handle_monitor_scheduled_delete(request: web.Request) -> web.Response:
    """Cancels a scheduled drip post."""
    from pipeline import db
    qid = int(request.match_info["id"])
    ok = db.delete_scheduled_item(qid)
    return web.json_response({"status": "ok" if ok else "error"})

async def handle_monitor_post_update(request: web.Request) -> web.Response:
    """Updates SEO metadata for a post awaiting approval."""
    from pipeline import db
    post_id = int(request.match_info["id"])
    data = await request.json()
    updates = {}
    if "seo_title" in data:
        updates["seo_title"] = data["seo_title"].strip()
    if "seo_desc" in data:
        updates["seo_desc"] = data["seo_desc"].strip()
    if "seo_tags" in data:
        updates["seo_tags"] = data["seo_tags"]
    db.update_post(post_id, **updates)
    return web.json_response({"status": "ok", "post": db.get_post(post_id)})

async def cleanup_old_jobs():
    """Background task to remove temp work directories older than TTL."""
    while True:
        try:
            await asyncio.sleep(600)  # Check every 10 minutes
            now = time.time()
            # 1. Clear in-memory tracked expired jobs
            expired = [jid for jid, j in JOBS.items() if now - j.get("created_at", now) > config.JOB_TTL_SECONDS]
            for jid in expired:
                jdir = config.WORK_DIR / jid
                if jdir.exists():
                    import shutil
                    shutil.rmtree(jdir, ignore_errors=True)
                JOBS.pop(jid, None)
                logger.info(f"Purged expired job work directory: {jid}")

            # 2. Sweep any orphaned disk directories older than TTL
            if config.WORK_DIR.exists():
                for d in config.WORK_DIR.iterdir():
                    if d.is_dir() and (now - d.stat().st_mtime > config.JOB_TTL_SECONDS):
                        import shutil
                        shutil.rmtree(d, ignore_errors=True)
                        logger.info(f"Swept orphaned work directory: {d.name}")

        except Exception as e:
            logger.warning(f"Error during job cleanup: {e}")

async def handle_webhook_ingest(request: web.Request) -> web.Response:
    """
    Webhook endpoint for n8n automation and external radar scrapers.
    Accepts video URL and triggers end-to-end video processing.
    """
    secret = request.headers.get("X-Webhook-Secret") or request.query.get("secret")
    if config.WEBHOOK_SECRET and secret != config.WEBHOOK_SECRET:
        return web.json_response({"error": "Unauthorized webhook"}, status=401)

    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)

    url = data.get("url", "").strip()
    if not url:
        return web.json_response({"error": "Missing video url"}, status=400)

    job_id = f"n8n_{uuid.uuid4().hex[:6]}"
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    preset = data.get("preset", "gist")
    color_grade = data.get("color_grade", "capcut_viral")
    audio_mode = data.get("audio_mode", "outro_hook")
    watermark = data.get("watermark", config.DEFAULT_WATERMARK)
    callback_url = data.get("callback_url", "").strip()
    auto_upload = bool(data.get("auto_upload", False))
    tg_user = data.get("telegram_user_id")
    telegram_user_id = int(tg_user) if tg_user and str(tg_user).isdigit() else (int(config.TELEGRAM_CHAT_ID) if getattr(config, 'TELEGRAM_CHAT_ID', '') and str(config.TELEGRAM_CHAT_ID).isdigit() else None)
    video_format = data.get("video_format", "short")
    framing = data.get("framing", "blur")
    outro_cta = data.get("outro_cta", "comment_for_title")

    watermark_style = data.get("watermark_style", "wide_torso")
    caption_style = data.get("caption_style", "frosted_box")
    episode = int(data.get("episode", 0))
    series_name = data.get("series_name", "").strip()
    custom_title = data.get("title", "").strip() or data.get("custom_movie_title", "").strip()
    if episode > 0:
        ep_prefix = f"Part {episode} - " if not custom_title.lower().startswith("part") else ""
        custom_title = f"{ep_prefix}{custom_title}" if custom_title else f"Part {episode}"
    if series_name and not custom_title:
        custom_title = series_name

    # Register into processed_posts so it appears in the WebApp Review Queue and /queue
    post_id = 0
    try:
        from pipeline import db
        import re
        plat, _ = db.normalize_platform_url("auto", url)
        v_m = re.search(r'/video/(\d+)', url) or re.search(r'(?:v=|shorts/|youtu\.be/)([a-zA-Z0-9_-]{11})', url)
        v_id = v_m.group(1) if v_m else job_id
        post_id = db.record_post(
            source_id=0,
            platform=plat,
            video_id=v_id,
            source_url=url,
            title=custom_title or "Viral Short",
            uploader=data.get("uploader", "Creator"),
            job_dir=str(job_dir),
            thumbnail=data.get("thumbnail", ""),
            episode=episode,
            series_name=series_name,
            view_count=int(data.get("views", 0))
        )
        if not auto_upload:
            db.update_post(post_id, status="pending_approval")
    except Exception as dbe:
        logger.warning(f"Could not record post for webhook {job_id}: {dbe}")

    JOBS[job_id] = {
        "id": job_id,
        "status": "queued",
        "step": "ingest",
        "created_at": time.time(),
        "url": url,
        "job_dir": job_dir,
        "source_type": "url",
        "callback_url": callback_url,
        "auto_upload": auto_upload,
        "episode": episode,
        "series_name": series_name,
        "post_id": post_id
    }

    asyncio.create_task(execute_pipeline(
        job_id,
        preset_key=preset,
        start=data.get("start", 0),
        end=data.get("end", 60),
        note=data.get("note", f"n8n trigger: {series_name or 'viral radar'}"),
        watermark=watermark,
        custom_movie_title=custom_title,
        color_grade=color_grade,
        audio_mode=audio_mode,
        video_format=video_format,
        framing=framing,
        outro_cta=outro_cta,
        watermark_style=watermark_style,
        caption_style=caption_style,
        telegram_user_id=telegram_user_id,
        post_id=post_id
    ))

    return web.json_response({
        "status": "accepted",
        "job_id": job_id,
        "poll_url": f"/api/status/{job_id}",
        "video_url": f"/api/video/{job_id}",
        "callback_configured": bool(callback_url),
        "auto_upload": auto_upload,
        "message": "Job initiated successfully via n8n"
    })

async def run_faceless_pipeline(job_id: str, topic: str, data: dict):
    """Asynchronous background pipeline for faceless story generation."""
    job = JOBS.get(job_id)
    if not job:
        return

    job_dir = job["job_dir"]
    voice = data.get("voice", config.DEFAULT_VOICE)
    watermark = data.get("watermark", config.DEFAULT_WATERMARK)
    target_scenes = int(data.get("scenes", 4))
    caption_style = data.get("caption_style", "frosted_box")
    telegram_user_id = data.get("telegram_user_id")

    try:
        # Step 1: Script & Scene Breakdown
        job["step"] = "script"
        log_event(job_id, f"Generating viral scene-by-scene script for topic: '{topic[:45]}'")
        script_data = await asyncio.to_thread(story_generator.generate_scene_script, topic, target_scenes=target_scenes)
        scenes = script_data.get("scenes", [])
        job["title"] = script_data.get("title", f"{topic} #Shorts")
        job["description"] = script_data.get("full_narration", "")
        job["hashtags"] = script_data.get("hashtags", ["Shorts", "Viral"])

        # Step 2: Scene Visual Assets
        job["step"] = "scenes"
        log_event(job_id, f"Creating dynamic visual scenes ({len(scenes)} scenes)")
        image_paths = []
        bg_colors = [(15, 23, 42), (17, 24, 39), (24, 24, 27), (30, 27, 75), (19, 35, 47)]
        for idx, s in enumerate(scenes):
            img_p = job_dir / f"scene_{idx:02d}.jpg"
            color = bg_colors[idx % len(bg_colors)]
            img = Image.new("RGB", (config.TARGET_WIDTH, config.TARGET_HEIGHT), color=color)
            d = ImageDraw.Draw(img)
            d.rectangle([(40, 40), (config.TARGET_WIDTH - 40, config.TARGET_HEIGHT - 40)], outline=(80, 90, 120), width=4)
            img.save(img_p, quality=95)
            image_paths.append(img_p)

        # Step 3: Render Ken Burns Video + Voice + Karaoke Subtitles
        job["step"] = "render"
        log_event(job_id, "Rendering motion video, neural voiceover, and safe-zone karaoke captions...")

        def on_faceless_progress(pct: int, msg: str = ""):
            job["render_pct"] = pct
            job["last_log"] = msg or f"Rendering Ken Burns motion frames: {pct}%"
            log_event(job_id, f"[{pct}%] {msg}")

        async with RENDER_SEMAPHORE:
            out_path = await story_generator.assemble_faceless_short(
                job_dir=job_dir,
                image_paths=image_paths,
                script_data=script_data,
                voice=voice,
                watermark=watermark,
                caption_style=caption_style,
                progress_fn=on_faceless_progress
            )

        job["status"] = "success"
        job["output_video"] = out_path
        job["step"] = "complete"
        log_event(job_id, "Faceless Short generated successfully!")

        # Deliver to Telegram user if requested
        if telegram_user_id and config.TELEGRAM_BOT_TOKEN:
            try:
                from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
                t_bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
                cap = (
                    f"🎬 **Faceless AI Short Ready!**\n\n"
                    f"📌 **Title**: {job['title']}\n"
                    f"🎯 **Hook**: _{script_data.get('hook', '')}_\n\n"
                    f"📝 **Scenes**: `{len(scenes)} visual scenes`\n"
                    f"🏷️ **Hashtags**: #{' #'.join(job['hashtags'])}"
                )
                with open(out_path, "rb") as vf:
                    await t_bot.send_video(
                        chat_id=telegram_user_id,
                        video=vf,
                        caption=cap[:1024],
                        supports_streaming=True
                    )
            except Exception as tg_err:
                log_event(job_id, f"Telegram notification skipped: {tg_err}", level="WARNING")

    except Exception as e:
        logger.exception(f"Faceless story job {job_id} failed: {e}")
        job["status"] = "error"
        job["error"] = str(e)
        log_event(job_id, f"Pipeline execution failed: {e}", level="ERROR")

async def handle_story_generate(request: web.Request) -> web.Response:
    """REST endpoint to trigger automated faceless story video generation."""
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body"}, status=400)

    topic = data.get("topic", "").strip()
    if not topic:
        return web.json_response({"error": "Topic or script required"}, status=400)

    job_id = f"faceless_{uuid.uuid4().hex[:8]}"
    job_dir = config.WORK_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    JOBS[job_id] = {
        "id": job_id,
        "status": "queued",
        "step": "script",
        "created_at": time.time(),
        "topic": topic,
        "job_dir": job_dir,
        "source_type": "faceless_story"
    }

    asyncio.create_task(run_faceless_pipeline(job_id, topic, data))
    return web.json_response({
        "status": "queued",
        "job_id": job_id,
        "poll_url": f"/api/status/{job_id}",
        "video_url": f"/api/video/{job_id}"
    })

def create_app() -> web.Application:
    """Configures the aiohttp web application and routing."""
    app = web.Application(client_max_size=config.MAX_UPLOAD_SIZE)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/presets", handle_presets)
    app.router.add_get("/api/color_grades", handle_color_grades)
    app.router.add_get("/api/inspect", handle_inspect)
    app.router.add_post("/api/upload", handle_upload)
    app.router.add_post("/api/process_link", handle_process_link)
    app.router.add_post("/api/process", handle_process)
    app.router.add_get("/api/status/{job_id}", handle_status)
    app.router.add_get("/api/logs", handle_logs)
    app.router.add_get("/api/logs/{job_id}", handle_logs)
    app.router.add_get("/api/video/{job_id}", handle_video)
    app.router.add_post("/api/youtube_upload/{job_id}", handle_youtube_upload)
    app.router.add_post("/api/webhook/ingest", handle_webhook_ingest)
    app.router.add_post("/api/story/generate", handle_story_generate)
    
    # Monitor & Approval Queue API
    app.router.add_get("/api/monitor/settings", handle_monitor_settings_get)
    app.router.add_post("/api/monitor/settings", handle_monitor_settings_post)
    app.router.add_get("/api/monitor/sources", handle_monitor_sources_get)
    app.router.add_post("/api/monitor/sources", handle_monitor_sources_post)
    app.router.add_delete("/api/monitor/sources/{id}", handle_monitor_source_delete)
    app.router.add_post("/api/monitor/sources/{id}/toggle", handle_monitor_source_toggle)
    app.router.add_post("/api/monitor/sources/{id}/cadence", handle_monitor_source_cadence)
    app.router.add_post("/api/monitor/inspect", handle_monitor_inspect)
    app.router.add_post("/api/monitor/queue_selection", handle_monitor_queue_selection)
    app.router.add_get("/api/monitor/scheduled", handle_monitor_scheduled_get)
    app.router.add_delete("/api/monitor/scheduled/{id}", handle_monitor_scheduled_delete)
    app.router.add_post("/api/monitor/check_now", handle_monitor_check_now)
    app.router.add_get("/api/monitor/pending", handle_monitor_pending)
    app.router.add_get("/api/monitor/posts", handle_monitor_posts)
    app.router.add_post("/api/monitor/posts/{id}/update", handle_monitor_post_update)
    app.router.add_post("/api/monitor/approve/{id}", handle_monitor_approve)
    app.router.add_post("/api/monitor/discard/{id}", handle_monitor_discard)

    # Cookies & Session Auth API
    app.router.add_get("/api/cookies", handle_cookies_get)
    app.router.add_post("/api/cookies", handle_cookies_post)
    app.router.add_delete("/api/cookies", handle_cookies_delete)
    app.router.add_get("/api/cookies/download", handle_cookies_download)

    # YouTube Channel OAuth Token API
    app.router.add_get("/api/youtube_token", handle_youtube_token_get)
    app.router.add_post("/api/youtube_token", handle_youtube_token_post)
    app.router.add_delete("/api/youtube_token", handle_youtube_token_delete)
    app.router.add_get("/api/youtube_token/raw", handle_youtube_token_raw)
    app.router.add_get("/api/youtube/oauth/start", handle_youtube_oauth_start)
    app.router.add_get("/api/youtube/oauth/callback", handle_youtube_oauth_callback)
    app.router.add_post("/api/youtube/oauth/exchange", handle_youtube_oauth_exchange)

    app.router.add_static("/", config.WEBAPP_DIR)
    return app

async def start_web_server():
    """Starts the web server in the background."""
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, config.WEBAPP_HOST, config.WEBAPP_PORT)
    await site.start()
    asyncio.create_task(cleanup_old_jobs())
    logger.info(f"🚀 Telegram Mini App Server running at http://{config.WEBAPP_HOST}:{config.WEBAPP_PORT}")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(create_app(), host=config.WEBAPP_HOST, port=config.WEBAPP_PORT)
