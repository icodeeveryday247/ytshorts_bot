"""Edge-TTS neural voiceover generator with WordBoundary precision."""
import logging
from dataclasses import dataclass
from pathlib import Path
import edge_tts

logger = logging.getLogger(__name__)

@dataclass
class Word:
    text: str
    start: float
    end: float

async def synthesize_voiceover(text: str, voice: str, out_audio_path: Path, rate: str = "+0%") -> list[Word]:
    """
    Synthesizes natural neural voiceover and captures exact word-level timestamps.
    Returns a list of Word dataclasses with start and end seconds.
    """
    communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words: list[Word] = []

    with open(out_audio_path, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start_sec = chunk["offset"] / 1e7
                dur_sec = chunk["duration"] / 1e7
                words.append(Word(chunk["text"], start_sec, start_sec + dur_sec))

    if not words:
        logger.warning("TTS completed but returned no word boundaries; using estimated timing.")
        # Fallback word estimation if boundaries are empty
        raw_words = text.split()
        total_dur = 30.0
        step = total_dur / max(len(raw_words), 1)
        for i, w in enumerate(raw_words):
            words.append(Word(w, i * step, (i + 1) * step))

    return words
