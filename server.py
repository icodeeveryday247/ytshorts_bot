"""Asynchronous HTTP Web Server powering Telegram Mini App & High-Capacity Uploads."""
import os
import uuid
import time
import asyncio
import logging
from pathlib import Path
from aiohttp import web
import config
from pipeline import ingest, script, tts, captions, render, upload

logger = logging.getLogger(__name__)

# In-memory tracking of active jobs
JOBS = {}
RENDER_SEMAPHORE = asyncio.Semaphore(1)  # Concurrency limit for CPU-intensive FFmpeg renders only

async def handle_health(request: web.Request) -> web.Response:
    """Lightweight keep-alive & health check endpoint for UptimeRobot/cron-job."""
    return web.json_response({"status": "ok", "service": "shorts-studio", "timestamp": time.time()})

async def handle_index(request: web.Request) -> web.FileResponse:
    """Serves the Telegram Mini App entry point."""
    return web.FileResponse(config.WEBAPP_DIR / "index.html")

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
                           watermark_style: str = "cover",
                           telegram_user_id: int = None):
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
            clip_path, meta_dict = await asyncio.to_thread(ingest.download_clip, job["url"], job_dir, start=start, end=end)
            job["video_path"] = clip_path
            job["title"] = meta_dict.get("title") or clip_path.stem
        else:
            clip_path = job["video_path"]
            meta_dict = {"title": job.get("title", "")}

        # Calculate duration
        dur_info = await asyncio.to_thread(render.probe_video_stream, clip_path)
        max_limit = config.MAX_LONG_DURATION if video_format == "long" else config.MAX_SHORT_DURATION
        effective_dur = min(max(dur_info["duration"], 10.0), max_limit)

        # Step 2: AI Script generation with Multimodal Vision & Movie Identification
        job["step"] = "script"
        script_data = None
        preset = config.PRESETS.get(preset_key, config.PRESETS["recap"])

        if preset_key != "quick_transform":
            # For long videos, generate a scene intro/overview script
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

        # Step 3: Neural Voiceover & ASS Karaoke Captions (Audio Mode Aware)
        voice_file = None
        ass_file = None
        voice_delay_sec = 0.0

        if audio_mode == "original_only" or preset_key == "quick_transform":
            # 100% Original Audio: No AI voiceover, clean watermark on screen, no subtitles covering actors
            job["step"] = "tts_skipped"
            voice_file = None
            ass_path = job_dir / "watermark.ass"
            captions.write_karaoke_ass([], ass_path, watermark=watermark or config.DEFAULT_WATERMARK)
            ass_file = "watermark.ass"
            voice_delay_sec = 0.0

        elif audio_mode == "outro_hook":
            # Outro Hook: Original audio plays 100% untouched. At video end, our hook voice & captions kick in!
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

            words = await tts.synthesize_voiceover(outro_text, voice, voice_path)
            voice_info = await asyncio.to_thread(render.probe_video_stream, voice_path)
            voice_dur = voice_info.get("duration", 3.2)
            voice_delay_sec = max(0.0, effective_dur - voice_dur - 0.3)

            # Karaoke subtitles are offset so they only appear when outro hook speaks
            captions.write_karaoke_ass(words, ass_path, watermark=watermark or config.DEFAULT_WATERMARK, time_offset=voice_delay_sec)
            voice_file = "voice.mp3"
            ass_file = "cap.ass"

        else:
            # "full_ai" or "mute_original": Full narration across the entire clip
            job["step"] = "tts"
            voice = preset.get("voice", config.DEFAULT_VOICE)
            voice_path = job_dir / "voice.mp3"
            ass_path = job_dir / "cap.ass"

            narration_text = (script_data.get("narration") if script_data else "") or "Enjoy this incredible scene."
            words = await tts.synthesize_voiceover(narration_text, voice, voice_path)
            captions.write_karaoke_ass(words, ass_path, watermark=watermark or config.DEFAULT_WATERMARK, time_offset=0.0)
            voice_file = "voice.mp3"
            ass_file = "cap.ass"
            voice_delay_sec = 0.0

        # Step 4: High-Speed FFmpeg Render (CPU Concurrency Controlled)
        job["step"] = "render"
        out_filename = "short.mp4" if video_format == "short" else "video.mp4"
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
                watermark_style=watermark_style
            )

        job["status"] = "success"
        job["step"] = "complete"
        job["output_video"] = out_path
        job["video_url"] = f"/api/video/{job_id}"
        logger.info(f"Pipeline finished successfully for job {job_id} ({video_format})")

        # Deliver directly to user in Telegram if user ID is known
        if telegram_user_id and config.TELEGRAM_BOT_TOKEN:
            try:
                from telegram import Bot
                t_bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
                label = "🔥 **Topic / Gist**" if job.get("content_type") == "gist" else "🍿 **Movie**"
                cap = (
                    f"🎉 **Your Video is Ready!**\n\n"
                    f"🎬 **Title**: {job.get('title', 'Video')}\n"
                    f"{label}: {job.get('movie_title', 'Auto-Detected')}\n"
                    f"🎵 **Music**: {job.get('music_track', 'Original Audio')}\n"
                )
                with open(out_path, "rb") as vf:
                    await t_bot.send_video(
                        chat_id=telegram_user_id,
                        video=vf,
                        caption=cap[:1024],
                        supports_streaming=True
                    )
                logger.info(f"Sent finished video directly to Telegram user {telegram_user_id}")
            except Exception as e:
                logger.warning(f"Could not deliver video to Telegram user {telegram_user_id}: {e}")

    except Exception as e:
        logger.exception(f"Job {job_id} pipeline execution failed: {e}")
        job["status"] = "error"
        job["error"] = str(e)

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
    watermark_style = data.get("watermark_style", "cover")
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
        telegram_user_id=telegram_user_id
    ))
    return web.json_response({"status": "processing", "job_id": job_id})

async def handle_status(request: web.Request) -> web.Response:
    """Returns real-time progress for polling."""
    job_id = request.match_info["job_id"]
    job = JOBS.get(job_id)
    if not job:
        return web.json_response({"status": "not_found"}, status=404)

    return web.json_response({
        "job_id": job_id,
        "status": job.get("status"),
        "step": job.get("step"),
        "error": job.get("error"),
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

    res = await asyncio.to_thread(
        upload.upload_short,
        video_path=job["output_video"],
        title=job.get("title", "Viral Short #Shorts"),
        description=job.get("description", "#Shorts #Viral"),
        tags=job.get("hashtags", ["Shorts", "Viral"])
    )
    return web.json_response(res)

async def cleanup_old_jobs():
    """Background task to remove temp work directories older than TTL."""
    while True:
        try:
            await asyncio.sleep(600)  # Check every 10 minutes
            now = time.time()
            expired = [jid for jid, j in JOBS.items() if now - j.get("created_at", now) > config.JOB_TTL_SECONDS]
            for jid in expired:
                jdir = config.WORK_DIR / jid
                if jdir.exists():
                    import shutil
                    shutil.rmtree(jdir, ignore_errors=True)
                JOBS.pop(jid, None)
                logger.info(f"Purged expired job work directory: {jid}")
        except Exception as e:
            logger.warning(f"Error during job cleanup: {e}")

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
    app.router.add_get("/api/video/{job_id}", handle_video)
    app.router.add_post("/api/youtube_upload/{job_id}", handle_youtube_upload)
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
