"""Gemini Multimodal Narration & High-CTR Metadata Generator with Movie/Music Identification."""
import time
import json
import logging
import subprocess
from pathlib import Path
from PIL import Image
from google import genai
from google.genai import types
import config

logger = logging.getLogger(__name__)

FAIR_USE_DISCLAIMER = (
    "© All videos, music, images and graphics used in this video belong to their "
    "respective owners and I, or this channel, do not claim any rights to them. "
    "ALL RIGHTS BELONG TO THEIR RESPECTIVE OWNERS. © I DO NOT OWN ANYTHING BUT THE EDITING. "
    "This video is strictly for educational purposes and demonstrates my editing skills.\n\n"
    "Thank you for watching!"
)

def format_viral_description(topic_title: str, music_track: str, hashtags: list[str], 
                             content_type: str = "gist", attribution: str = "") -> str:
    """
    Builds the high-converting, professional YouTube description format:
    - Topic / Celebrity Gist OR Movie credit
    - Music / Audio credit
    - Standard Copyright Fair Use / Editing Disclaimer
    - Comprehensive viral hashtags
    """
    lines = []
    if topic_title:
        label = "Movie" if content_type == "movie" else "Topic / Gist"
        lines.append(f"{label}: {topic_title}")
    if music_track:
        lines.append(f"Music: {music_track}")

    lines.append("")
    lines.append(FAIR_USE_DISCLAIMER)

    if attribution:
        lines.append(f"\n{attribution}")

    if hashtags:
        # Format as clean '#tag1 #tag2 #tag3'
        clean_tags = [f"#{t.lstrip('#')}" for t in hashtags if t.strip()]
        lines.append(f"\nHashtags: {' '.join(clean_tags)}")

    return "\n".join(lines).strip()


def extract_sampled_frames(video_path: Path, out_dir: Path, max_frames: int = 3) -> list[Image.Image]:
    """Extracts keyframe thumbnail images using ffmpeg for Gemini multimodal inspection."""
    frames = []
    try:
        from pipeline import render
        ffmpeg_bin = render.get_ffmpeg_bin()
        frame_pattern = str(out_dir / "gemini_frame_%02d.jpg")
        cmd = [
            ffmpeg_bin, "-y", "-i", str(video_path),
            "-vf", "select='not(mod(n\\,90))',scale=640:-1",
            "-vframes", str(max_frames),
            frame_pattern
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            for p in sorted(out_dir.glob("gemini_frame_*.jpg")):
                try:
                    img = Image.open(p).copy()
                    frames.append(img)
                except Exception as img_err:
                    logger.warning(f"Failed to open frame {p}: {img_err}")
    except Exception as e:
        logger.warning(f"Frame extraction for Gemini vision skipped: {e}")
    return frames


def generate_script(title: str, mode: str = "recap", note: str = "", 
                    seconds: float = 30.0, video_path: Path = None, job_dir: Path = None,
                    custom_movie_title: str = "", custom_music_track: str = "",
                    outro_cta: str = "comment_for_title", source_meta: dict = None) -> dict:
    """
    Generates viral narration script and metadata using Gemini Vision + JSON mode.
    Supports:
    - Movie/Show identification (via custom override or AI detection from visual frames)
    - Music identification (from metadata or AI detection)
    - Outro engagement loop ("Like, follow and comment for the movie title!") vs direct reveal
    - Professional description layout with fair use disclaimer and 12-16 viral hashtags
    """
    preset = config.PRESETS.get(mode, config.PRESETS["gist"])
    target_words = int(min(max(seconds, 15), config.MAX_SHORT_DURATION) * 2.3)
    meta = source_meta or {}

    is_gist = (mode == "gist") or ("gist" in (note or "").lower()) or ("entertainment" in (note or "").lower())
    content_type = "gist" if is_gist else "movie"

    # Initial fallbacks
    detected_movie = custom_movie_title or meta.get("title", title)
    detected_music = custom_music_track or (f"{meta.get('track', '')} - {meta.get('artist', '')}".strip(" -")) or "Original Sound"

    if is_gist:
        default_hashtags = [
            "gist", "celebritygossip", "entertainment", "viralnews", "trending", 
            "shorts", "fyp", "celebrity", "drama", "afrobeats", "viral"
        ]
        if outro_cta == "comment_for_title":
            hook_outro = "Drop your thoughts below, like, and follow for more daily celebrity gist and updates!"
        else:
            hook_outro = "What are your thoughts on this moment? Follow BRAT GIST for daily entertainment updates!"

        fallback_narration = (
            f"You won't believe what just went down! Notice the energy in the room and how everyone is reacting. "
            f"Moments like this always get people talking across social media. {hook_outro}"
        )
    else:
        default_hashtags = [
            "aftereffects", "edit", "edits", "editing", "viral", "shorts", 
            "trending", "cinema", "movieedits", "fyp"
        ]
        if outro_cta == "comment_for_title":
            hook_outro = "Drop a like, follow for daily edits, and comment below for the full movie title!"
        else:
            hook_outro = f"This unforgettable scene from {detected_movie} is pure cinema gold. Follow for more daily edits!"

        fallback_narration = (
            f"Wait until you see how this scene unfolds. In {detected_movie}, "
            "every single movement and subtle reaction carries immense weight. "
            "Notice the atmosphere and raw tension building right before everything changes. "
            f"Moments like this remind us why cinema is undefeated. {hook_outro}"
        )

    fallback = {
        "movie_title": detected_movie,
        "topic_title": detected_movie,
        "content_type": content_type,
        "music_track": detected_music,
        "narration": fallback_narration,
        "title": f"{detected_movie[:60]} #Shorts",
        "description": format_viral_description(detected_movie, detected_music, default_hashtags, content_type=content_type),
        "hashtags": default_hashtags
    }

    if not config.GEMINI_API_KEY:
        logger.warning("No GEMINI_API_KEY provided; returning fallback script.")
        return fallback

    # Extract visual keyframes
    visual_frames = []
    if video_path and job_dir and video_path.exists():
        visual_frames = extract_sampled_frames(video_path, job_dir, max_frames=3)

    # Build outro instructions
    if is_gist:
        if outro_cta == "comment_for_title":
            outro_instruction = (
                "The very LAST sentence of the spoken script MUST be a viral engagement hook to drive comments: "
                "'Drop your thoughts in the comments, and follow for more daily celebrity gist and updates!'."
            )
        else:
            outro_instruction = (
                "End with an engaging wrap-up: 'Follow BRAT GIST for more daily entertainment and viral updates!'."
            )
        topic_spec = (
            f"Confirmed Celebrity Headline / Event: '{custom_movie_title}'" if custom_movie_title else
            "Inspect the video keyframes, celebrities, event banners, and title to identify the EXACT celebrity names, event, or drama headline (e.g. Medikal and Fella Makafui at Shatta Fest)!"
        )
    else:
        if outro_cta == "comment_for_title":
            outro_instruction = (
                "The very LAST sentence of the spoken script MUST be a viral engagement hook to drive comments: "
                "'Like, follow and comment for the movie title!' or 'Drop a comment if you want the movie title, and follow for more daily edits!'."
            )
        else:
            outro_instruction = (
                "Mention the movie title naturally in the narration and end with: "
                "'Follow for more daily movie scenes and edits!'."
            )
        topic_spec = (
            f"Confirmed Movie/Show Title: '{custom_movie_title}'" if custom_movie_title else
            "User did not provide a movie title. Inspect the visual keyframes, actors, characters, costumes, "
            "and video title to identify the EXACT movie franchise, TV show, or clip origin!"
        )

    music_spec = f"Confirmed Song Track: '{custom_music_track}'" if custom_music_track else (
        f"Audio metadata hint: '{meta.get('track', '')} {meta.get('artist', '')}'. If known, state the song name, otherwise suggest a fitting sound."
    )

    niche_label = "Celebrity Gist & Entertainment News" if is_gist else "Cinematic Movie Scene"
    prompt = f"""You write narration, topic identification, and viral metadata for a 9:16 vertical YouTube Short.
Channel Niche: {niche_label} (BRAT GIST & ENTERTAINMENT)

INPUT CONTEXT:
- Video Title: {title}
- Source Description: {meta.get('description', '')[:250]}
- Additional Angle: {note or 'None'}
- {topic_spec}
- {music_spec}
- Narration Vibe: {preset['title']}
- Style Guide: {preset['prompt']}

RULES:
- Word count: roughly {target_words} spoken words (fits in {int(seconds)} seconds).
- Hook: The very first sentence MUST be an irresistible curiosity hook under 10 words.
- Outro: {outro_instruction}
- Narration text: Spoken words ONLY. No sound effects, no stage directions, no asterisks, no emojis, no hashtags.
- Title: High-CTR, curiosity-driven YouTube title (maximum 70 characters) ending with '#Shorts'.
- Hashtags: 12 to 16 viral hashtags fitting the niche.

Return ONLY a JSON object:
{{
  "movie_title": "Identified Celebrity Event or Movie Title (e.g. Medikal and Fella Makafui at Shatta Fest)",
  "topic_title": "Identified Celebrity Event or Movie Title",
  "music_track": "Song Name - Artist (e.g. Original Audio)",
  "narration": "Spoken script...",
  "seo_title": "High-CTR Title #Shorts",
  "hashtags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8", "tag9", "tag10", "tag11", "tag12"]
}}"""

    try:
        client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=15000))
    except Exception as init_err:
        logger.warning(f"Failed to initialize Gemini client: {init_err}")
        return fallback

    # Try multimodal first, with automatic text fallback and retry on 503 high demand
    for model_name in config.GEMINI_MODELS:
        candidate_contents = [
            ([*visual_frames, prompt] if visual_frames else prompt),
            prompt  # text-only fallback if visual frames overload endpoint
        ]
        
        for contents in candidate_contents:
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config={"response_mime_type": "application/json"}
                )
                data = json.loads(resp.text)
                if data.get("narration"):
                    final_movie = custom_movie_title or data.get("movie_title") or detected_movie
                    final_music = custom_music_track or data.get("music_track") or detected_music
                    seo_title = data.get("seo_title") or data.get("title") or title
                    if "#Shorts" not in seo_title:
                        seo_title = f"{seo_title.strip()} #Shorts"

                    raw_tags = data.get("hashtags", default_hashtags)
                    clean_tags = [t.lstrip("#") for t in raw_tags if t.strip()]

                    full_description = format_viral_description(
                        topic_title=final_movie,
                        music_track=final_music,
                        hashtags=clean_tags,
                        content_type=content_type
                    )

                    logger.info(f"Generated viral script with model {model_name}: '{final_movie}'")
                    return {
                        "movie_title": final_movie,
                        "topic_title": final_movie,
                        "content_type": content_type,
                        "music_track": final_music,
                        "narration": data["narration"].strip(),
                        "title": seo_title[:90],
                        "description": full_description,
                        "hashtags": clean_tags
                    }
            except Exception as e:
                err_str = str(e)
                if "503" in err_str:
                    logger.warning(f"Model {model_name} busy (503). Retrying...")
                    time.sleep(1.0)
                else:
                    logger.warning(f"Gemini {model_name} failed: {e}. Trying alternative...")
                continue

    logger.warning("All Gemini model attempts exhausted or timed out; proceeding with curated fallback script.")
    return fallback


def find_viral_hook(transcript: str, target_duration: int = 45) -> dict:
    """
    Autonomous Viral Hook & Highlight Finder (BestofAI Opus Clip / Clipfly pattern).
    Uses Gemini to analyze long video transcripts and identify the exact 30-55s timestamp
    window with the highest retention hook score for TikTok/YouTube Shorts.
    """
    if not config.GEMINI_API_KEY or not transcript:
        return {"start_sec": 0, "end_sec": min(target_duration, 55), "hook_score": 7.0, "hook_line": "Check out this clip!"}

    client = genai.Client(api_key=config.GEMINI_API_KEY)
    prompt = (
        f"You are a viral YouTube Shorts editor (like Opus Clip). Analyze this transcript from a video:\n\n"
        f"\"\"\"{transcript[:8000]}\"\"\"\n\n"
        f"Identify the single most viral {target_duration}-second clip that has an irresistible opening hook, "
        f"high emotional intensity, or a satisfying payoff. Return strictly a JSON object with schema:\n"
        f"{{\n"
        f"  \"start_sec\": <number, approximate start in seconds>,\n"
        f"  \"end_sec\": <number, approximate end in seconds>,\n"
        f"  \"hook_line\": \"<first captivating sentence spoken>\",\n"
        f"  \"hook_score\": <number between 1.0 and 10.0>,\n"
        f"  \"reason\": \"<1 sentence explanation of why this goes viral>\"\n"
        f"}}"
    )

    for model_name in config.GEMINI_MODELS:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.3
                )
            )
            if resp.text:
                data = json.loads(resp.text)
                logger.info(f"🎯 AI Viral Hook located: {data.get('start_sec')}s - {data.get('end_sec')}s (Score: {data.get('hook_score')}/10)")
                return data
        except Exception as e:
            logger.warning(f"Hook extraction failed with {model_name}: {e}")
            continue

    return {"start_sec": 0, "end_sec": target_duration, "hook_score": 7.5, "hook_line": "Watch what happens next!"}
