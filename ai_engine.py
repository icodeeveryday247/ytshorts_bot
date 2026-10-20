import os
import uuid
import json
import logging
import asyncio
from dataclasses import dataclass
import edge_tts
from google import genai
from config import GEMINI_API_KEY, TEMP_DIR, PRESET_MODES, CAPTION_FONT

logger = logging.getLogger(__name__)

WHITE = r"{\c&H00FFFFFF&}"
YELLOW = r"{\c&H0000FFFF&}"
POP = r"{\fscx115\fscy115\t(0,90,\fscx100\fscy100)}"

@dataclass
class Word:
    text: str
    start: float
    end: float

class AIEngine:
    def __init__(self, api_key: str = GEMINI_API_KEY):
        self.api_key = api_key
        if self.api_key:
            self.client = genai.Client(api_key=self.api_key)
        else:
            self.client = None

    def generate_script(self, video_title: str, mode: str = "movie_recap", 
                        custom_context: str = "", seconds: float = 30.0) -> dict:
        """
        Uses Gemini API with JSON mode to generate narration, SEO title, description, and hashtags.
        Returns a dict: {"narration": str, "title": str, "description": str, "hashtags": list[str]}
        """
        fallback_res = {
            "narration": f"Check out this unbelievable moment from {video_title}! Watch until the very end and subscribe for more daily shorts.",
            "title": f"{video_title[:60]} #Shorts",
            "description": f"Amazing viral clip from {video_title}. Subscribe for daily high-energy shorts!",
            "hashtags": ["Shorts", "Viral", "Trending"]
        }

        if not self.client:
            logger.warning("No GEMINI_API_KEY provided. Using default fallback.")
            return fallback_res

        preset_info = PRESET_MODES.get(mode, PRESET_MODES["movie_recap"])
        base_prompt = preset_info.get("prompt", "Write a punchy, exciting narration script for a short video.")
        target_words = int(min(max(seconds, 15), 55) * 2.3)

        prompt = f"""You write narration and metadata for a viral 9:16 vertical YouTube Short.

INPUT CONTEXT:
- Video Title: {video_title}
- Additional Details/Notes: {custom_context or 'None'}
- Mode / Vibe: {preset_info.get('title', mode)}
- Narration Style Guide: {base_prompt}

RULES:
- Word count: roughly {target_words} spoken words (fits in {int(seconds)} seconds).
- Hook: The very first sentence MUST be a magnetic hook under 10 words.
- Narration text: Spoken words ONLY. No sound effects, no stage directions, no asterisks, no quotes, no emojis.
- SEO Title: High-CTR, curiosity-driven YouTube title (maximum 70 characters).
- Description: Engaging summary with a call to subscribe (maximum 250 characters).
- Hashtags: 3 to 4 viral hashtags without the '#' symbol.

Return ONLY a JSON object with this exact structure:
{{
  "narration": "Spoken script here...",
  "title": "Curiosity Hook Title",
  "description": "Engaging description...",
  "hashtags": ["Tag1", "Tag2", "Tag3"]
}}"""

        candidate_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]
        for model_name in candidate_models:
            try:
                response = self.client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config={"response_mime_type": "application/json"}
                )
                data = json.loads(response.text)
                if data.get("narration"):
                    title = data.get("title", video_title).strip()
                    if "#Shorts" not in title:
                        title = f"{title} #Shorts"
                    logger.info(f"Generated AI script and SEO metadata using {model_name}")
                    return {
                        "narration": data["narration"].strip(),
                        "title": title[:90],
                        "description": data.get("description", "").strip(),
                        "hashtags": [t.lstrip("#") for t in data.get("hashtags", ["Shorts", "Viral"])][:4]
                    }
            except Exception as e:
                logger.warning(f"Gemini API model {model_name} failed: {e}. Trying fallback...")

        return fallback_res

    def _ts(self, t: float) -> str:
        """Formats timestamp into ASS format (H:MM:SS.cs)."""
        return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

    def _groups(self, words: list[Word], size: int = 3):
        """Yields words grouped into small phrases with punctuation boundaries."""
        group = []
        for w in words:
            group.append(w)
            if len(group) == size or w.text.rstrip()[-1:] in ".?!,;:":
                yield group
                group = []
        if group:
            yield group

    def write_karaoke_ass(self, words: list[Word], ass_path: str, watermark: str = None):
        """
        Writes styled ASS file with word-by-word karaoke pop animation
        and channel brand badge overlay.
        """
        ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{CAPTION_FONT},76,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,50,50,380,1
Style: Watermark,{CAPTION_FONT},36,&H99FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,40,40,80,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        lines = [ass_header]
        if watermark:
            lines.append(f"Dialogue: 0,0:00:00.00,0:02:00.00,Watermark,,0,0,0,,{watermark}\n")

        for g in self._groups(words, size=3):
            for i, w in enumerate(g):
                end = g[i + 1].start if i + 1 < len(g) else w.end + 0.05
                text = " ".join((YELLOW if j == i else WHITE) + x.text.upper() for j, x in enumerate(g))
                lines.append(f"Dialogue: 1,{self._ts(w.start)},{self._ts(end)},Default,,0,0,0,,{POP}{text}\n")

        with open(ass_path, "w", encoding="utf-8") as f:
            f.writelines(lines)

    def create_watermark_ass(self, watermark: str) -> str:
        """Creates an ASS overlay file solely for the brand watermark badge."""
        unique_id = str(uuid.uuid4())[:8]
        output_subtitles_path = os.path.join(TEMP_DIR, f"watermark_{unique_id}.ass")
        self.write_karaoke_ass([], output_subtitles_path, watermark=watermark)
        return output_subtitles_path

    async def generate_voiceover_async(self, text: str, voice: str = "en-US-ChristopherNeural", 
                                      watermark: str = None) -> tuple[str, str, float]:
        """
        Uses edge-tts with WordBoundary streaming to generate natural neural voiceover
        and animated karaoke pop subtitles.
        Returns (audio_filepath, subtitles_filepath, duration_seconds).
        """
        unique_id = str(uuid.uuid4())[:8]
        output_audio_path = os.path.join(TEMP_DIR, f"tts_{unique_id}.mp3")
        output_subtitles_path = os.path.join(TEMP_DIR, f"sub_{unique_id}.ass")

        communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary")
        words: list[Word] = []

        with open(output_audio_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_file.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    s = chunk["offset"] / 1e7
                    words.append(Word(chunk["text"], s, s + chunk["duration"] / 1e7))

        duration = words[-1].end if words else 30.0
        self.write_karaoke_ass(words, output_subtitles_path, watermark=watermark)

        return output_audio_path, output_subtitles_path, duration

    def generate_voiceover(self, text: str, voice: str = "en-US-ChristopherNeural", 
                           watermark: str = None) -> tuple[str, str, float]:
        """Synchronous wrapper for generate_voiceover_async."""
        return asyncio.run(self.generate_voiceover_async(text, voice, watermark=watermark))

if __name__ == "__main__":
    engine = AIEngine()
    res = engine.generate_script("Harry Potter and Snape confrontation scene", mode="movie_recap")
    print("Generated Result:\n", res)
