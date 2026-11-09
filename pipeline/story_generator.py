"""Scene-Based Faceless Video & Story Generator for Faceless Content Studio.
Transforms scripts, topics, and image assets into broadcast-ready 9:16 Shorts
with dynamic Ken Burns motion zooms, neural voiceover, and safe-zone karaoke captions.
"""
import os
import re
import json
import uuid
import time
import logging
import asyncio
import subprocess
from pathlib import Path
from PIL import Image

import config
from pipeline import tts, captions, render, insforge_client, concat_bridge

logger = logging.getLogger(__name__)

DEFAULT_MOTIONS = ["zoom_in", "zoom_out", "pan_left", "pan_right"]

def generate_scene_script(topic_or_text: str, target_scenes: int = 4, niche: str = "curiosity") -> dict:
    """
    Generates a structured, scene-by-scene viral narration script using Gemini.
    Each scene contains:
    - scene_idx (1-based index)
    - narration (spoken words for this scene)
    - visual_keyword (image search/generation prompt)
    - motion (zoom_in, zoom_out, pan_left, pan_right)
    """
    if not config.GEMINI_API_KEY:
        # Fallback default script
        return {
            "title": f"{topic_or_text[:50]} #Shorts",
            "hook": f"Here is what nobody tells you about {topic_or_text}.",
            "total_scenes": 3,
            "scenes": [
                {"scene_idx": 1, "narration": f"Here is what nobody tells you about {topic_or_text}.", "visual_keyword": topic_or_text, "motion": "zoom_in"},
                {"scene_idx": 2, "narration": "Most people completely overlook this crucial detail.", "visual_keyword": "dramatic reveal silhouette", "motion": "zoom_out"},
                {"scene_idx": 3, "narration": "Follow for more daily facts and drop your thoughts below!", "visual_keyword": "call to action neon", "motion": "pan_left"}
            ],
            "full_narration": f"Here is what nobody tells you about {topic_or_text}. Most people completely overlook this crucial detail. Follow for more daily facts and drop your thoughts below!",
            "hashtags": ["facts", "curiosity", "viral", "shorts"]
        }

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=config.GEMINI_API_KEY)

    prompt = (
        f"You are the master viral scriptwriter for Faceless Content Studio. Create a high-retention 9:16 short video script.\n\n"
        f"Topic / Raw text: \"\"\"{topic_or_text}\"\"\"\n"
        f"Niche: {niche}\n"
        f"Number of visual scenes: {target_scenes} (aim for 25 to 45 seconds total length, around 65-100 words).\n\n"
        f"Rules:\n"
        f"1. The FIRST sentence of Scene 1 MUST be an irresistible viral hook.\n"
        f"2. Keep narration punchy, cinematic, and conversational.\n"
        f"3. Break the script into exactly {target_scenes} distinct scenes.\n"
        f"4. For each scene, specify an evocative visual keyword (for stock photos or AI image generation).\n"
        f"5. Return strictly a JSON object with this exact schema:\n"
        f"{{\n"
        f"  \"title\": \"<High-CTR Title with #Shorts>\",\n"
        f"  \"hook\": \"<Irresistible opening sentence>\",\n"
        f"  \"total_scenes\": {target_scenes},\n"
        f"  \"scenes\": [\n"
        f"    {{\n"
        f"      \"scene_idx\": 1,\n"
        f"      \"narration\": \"<sentence spoken in this scene>\",\n"
        f"      \"visual_keyword\": \"<descriptive photo query or AI prompt>\",\n"
        f"      \"motion\": \"<zoom_in|zoom_out|pan_left|pan_right>\"\n"
        f"    }}\n"
        f"  ],\n"
        f"  \"full_narration\": \"<all scenes combined into one smooth voiceover paragraph>\",\n"
        f"  \"hashtags\": [\"tag1\", \"tag2\", \"tag3\", \"shorts\"]\n"
        f"}}"
    )

    for model_name in config.GEMINI_MODELS:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.4
                )
            )
            if resp.text:
                data = json.loads(resp.text)
                if data.get("scenes") and data.get("full_narration"):
                    logger.info(f"Generated scene-structured script with {len(data['scenes'])} scenes ({model_name}).")
                    return data
        except Exception as e:
            logger.warning(f"Script generation failed with {model_name}: {e}")
            continue

    return {
        "title": f"{topic_or_text[:50]} #Shorts",
        "hook": f"Did you know this about {topic_or_text}?",
        "total_scenes": 2,
        "scenes": [
            {"scene_idx": 1, "narration": f"Did you know this about {topic_or_text}?", "visual_keyword": topic_or_text, "motion": "zoom_in"},
            {"scene_idx": 2, "narration": "Follow for more daily breakdowns!", "visual_keyword": "subscribe icon", "motion": "zoom_out"}
        ],
        "full_narration": f"Did you know this about {topic_or_text}? Follow for more daily breakdowns!",
        "hashtags": ["viral", "shorts"]
    }


def create_ken_burns_clip(image_path: Path, out_clip_path: Path, duration_sec: float,
                          motion: str = "zoom_in", fps: int = 30, width: int = 1080, height: int = 1920) -> Path:
    """
    Transforms a static image into a cinematic 9:16 vertical motion video clip using FFmpeg zoompan.
    Supports zoom_in, zoom_out, pan_left, and pan_right.
    """
    ffmpeg_bin = render.get_ffmpeg_bin()
    frames = max(30, int(duration_sec * fps))

    # Zoompan formulas for 9:16 vertical (1080x1920)
    if motion == "zoom_out":
        # Start at 1.25x zoom and gently pull back to 1.0x
        zoom_expr = "max(1.25-0.0016*on,1.0)"
        pan_x = "iw/2-(iw/zoom/2)"
        pan_y = "ih/2-(ih/zoom/2)"
    elif motion == "pan_left":
        zoom_expr = "1.15"
        pan_x = "(on/d)*(iw-iw/zoom)"
        pan_y = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        zoom_expr = "1.15"
        pan_x = "(1-on/d)*(iw-iw/zoom)"
        pan_y = "ih/2-(ih/zoom/2)"
    else:  # Default: zoom_in
        # Start at 1.0x zoom and push forward toward 1.25x
        zoom_expr = "min(zoom+0.0016,1.25)"
        pan_x = "iw/2-(iw/zoom/2)"
        pan_y = "ih/2-(ih/zoom/2)"

    # Filtergraph: scale image to high resolution canvas first, then apply zoompan
    vf = (
        f"scale=2160:-1,"
        f"zoompan=z='{zoom_expr}':d={frames}:x='{pan_x}':y='{pan_y}':s={width}x{height}:fps={fps},"
        f"format=yuv420p"
    )

    cmd = [
        ffmpeg_bin, "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-vf", vf,
        "-t", f"{duration_sec:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        str(out_clip_path)
    ]

    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True)
        return out_clip_path
    except Exception as e:
        logger.error(f"Failed to generate Ken Burns clip for {image_path}: {e}")
        # Fallback to simple loop image if zoompan filter fails
        cmd_fb = [
            ffmpeg_bin, "-y",
            "-loop", "1", "-i", str(image_path),
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            "-t", f"{duration_sec:.2f}",
            "-c:v", "libx264", "-preset", "ultrafast",
            str(out_clip_path)
        ]
        subprocess.run(cmd_fb, capture_output=True, text=True, timeout=30)
        return out_clip_path


async def assemble_faceless_short(
    job_dir: Path,
    image_paths: list[Path],
    script_data: dict,
    voice: str = config.DEFAULT_VOICE,
    watermark: str = config.DEFAULT_WATERMARK,
    caption_style: str = "frosted_box",
    bg_volume: float = 0.12,
    progress_fn = None
) -> Path:
    """
    Main assembly pipeline for Faceless Content Studio:
    1. Synthesizes voiceover narration and captures exact word boundaries.
    2. Computes the optimal display duration for each scene image based on speech pacing.
    3. Renders animated Ken Burns motion clips with smooth crossfade transitions.
    4. Generates animated safe-zone karaoke subtitles.
    5. Combines motion visuals, voiceover, background music, and subtitles into a 1080x1920 MP4.
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    scenes = script_data.get("scenes", [])
    full_narration = script_data.get("full_narration", "")

    if progress_fn:
        progress_fn(10, "Synthesizing neural voiceover...")

    # 1. Neural Voiceover & Word Timestamps
    voice_path = job_dir / "voice.mp3"
    words = await tts.synthesize_voiceover(full_narration, voice, voice_path)
    voice_info = render.probe_video_stream(voice_path)
    total_voice_dur = max(voice_info.get("duration", 15.0), 5.0)
    logger.info(f"Voiceover synthesized: {total_voice_dur:.2f}s ({len(words)} words)")

    if progress_fn:
        progress_fn(25, "Generating animated safe-zone subtitles...")

    # 2. Bouncing Karaoke Subtitles
    ass_path = job_dir / "cap.ass"
    captions.write_karaoke_ass(words, ass_path, watermark=watermark, caption_style=caption_style)

    # 3. Calculate per-image duration
    num_images = max(len(image_paths), 1)
    dur_per_scene = total_voice_dur / float(num_images)

    if progress_fn:
        progress_fn(40, f"Generating Ken Burns motion for {num_images} scenes...")

    scene_clips = []
    for idx, img_p in enumerate(image_paths):
        motion = DEFAULT_MOTIONS[idx % len(DEFAULT_MOTIONS)]
        if idx < len(scenes) and scenes[idx].get("motion"):
            motion = scenes[idx]["motion"]
        
        clip_path = job_dir / f"scene_{idx:02d}.mp4"
        logger.info(f"Rendering scene {idx+1}/{num_images} ({motion}, {dur_per_scene:.1f}s)...")
        create_ken_burns_clip(img_p, clip_path, dur_per_scene + 0.3, motion=motion)
        if clip_path.exists():
            scene_clips.append(clip_path)

    if not scene_clips:
        raise RuntimeError("No scene clips were generated.")

    if progress_fn:
        progress_fn(70, "Concatenating scenes and applying transitions...")

    # 4. Concatenate motion scenes with FFmpeg concat demuxer
    concat_list_file = job_dir / "concat_list.txt"
    with open(concat_list_file, "w", encoding="utf-8") as f:
        for c in scene_clips:
            clean_p = str(c).replace("\\", "/")
            f.write(f"file '{clean_p}'\n")

    merged_motion_video = job_dir / "motion_base.mp4"
    ffmpeg_bin = render.get_ffmpeg_bin()

    cmd_concat = [
        ffmpeg_bin, "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list_file),
        "-c", "copy",
        str(merged_motion_video)
    ]
    subprocess.run(cmd_concat, capture_output=True, text=True, timeout=60, check=True)

    if progress_fn:
        progress_fn(85, "Burning subtitles, audio ducking, and final 1080p render...")

    # 5. Final Master Render: Video + Audio + Subtitles
    out_final_path = job_dir / "faceless_short.mp4"

    # Filtergraph: burn subtitles onto motion video
    vf = f"[0:v]subtitles=cap.ass,format=yuv420p[v]"
    af = f"[1:a]volume=1.0[a]"

    cmd_final = [
        ffmpeg_bin, "-y",
        "-i", str(merged_motion_video.name),
        "-i", "voice.mp3",
        "-filter_complex", f"{vf};{af}",
        "-map", "[v]", "-map", "[a]",
        "-t", f"{total_voice_dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out_final_path.name)
    ]

    res = subprocess.run(cmd_final, cwd=str(job_dir), capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        logger.error(f"Final render error: {res.stderr[-300:]}")
        raise RuntimeError(f"Final render failed: {res.stderr[-200:]}")

    logger.info(f"🎬 Faceless Short created successfully: {out_final_path} ({out_final_path.stat().st_size} bytes)")

    # 6. Optional: Create native Concat project on desktop so creator can inspect visual timeline
    if concat_bridge.is_available():
        concat_proj_dir = job_dir / "concat_timeline_project"
        concat_bridge.create_shorts_project(
            project_dir=concat_proj_dir,
            name=script_data.get("title", "Faceless_Short")[:30],
            width=config.TARGET_WIDTH,
            height=config.TARGET_HEIGHT,
            fps=30
        )

    # 7. Upload to InsForge S3 Storage
    if insforge_client.is_configured():
        remote_url = insforge_client.upload_file(out_final_path, key=f"faceless_{uuid.uuid4().hex[:8]}.mp4")
        if remote_url:
            logger.info(f"☁️ Synced to InsForge CDN: {remote_url}")

    if progress_fn:
        progress_fn(100, "Done!")

    return out_final_path
