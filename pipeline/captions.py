"""High-retention word-by-word animated ASS karaoke captions in YouTube Shorts safe zone."""
from pathlib import Path
from pipeline.tts import Word
import config

WHITE = r"{\c&H00FFFFFF&}"
YELLOW = r"{\c&H0000FFFF&}"
POP = r"{\fscx115\fscy115\t(0,90,\fscx100\fscy100)}"

def _format_timestamp(seconds: float) -> str:
    """Formats seconds to ASS subtitle timestamp format (H:MM:SS.cs)."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def _group_words(words: list[Word], chunk_size: int = 3):
    """Groups words into small high-retention phrases respecting punctuation."""
    group = []
    for w in words:
        group.append(w)
        if len(group) == chunk_size or w.text.rstrip()[-1:] in ".?!,;:":
            yield group
            group = []
    if group:
        yield group

def write_karaoke_ass(words: list[Word], out_ass_path: Path, watermark: str = config.DEFAULT_WATERMARK, time_offset: float = 0.0, caption_style: str = "frosted_box"):
    """
    Generates an ASS subtitle file formatted specifically for YouTube Shorts:
    - Supports selectable styles:
      * 'frosted_box': Sleek semi-transparent dark backing box (masks floating watermarks underneath)
      * 'solid_box': 100% opaque black pill for complete watermark elimination
      * 'karaoke_pop': Classic high-contrast glowing outline with no bounding box
    - MarginV: 780 places text in the vertical middle third (100% clear of YouTube UI overlays).
    - Karaoke pop highlight animates the active word in electric yellow.
    - Watermark badge is rendered at the top-center safe zone.
    """
    if caption_style == "solid_box":
        # 100% opaque black box with 20px padding
        default_style = f"Style: Default,{config.CAPTION_FONT},76,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,3,20,0,2,60,60,780,1"
    elif caption_style == "karaoke_pop" or caption_style == "classic":
        # Classic outline without background box
        default_style = f"Style: Default,{config.CAPTION_FONT},78,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,60,60,780,1"
    else:
        # Default: Modern frosted glass backing box (Alex Hormozi / CapCut viral style)
        default_style = f"Style: Default,{config.CAPTION_FONT},76,&H00FFFFFF,&H000000FF,&H30000000,&H99000000,-1,0,0,0,100,100,0,0,3,16,2,2,60,60,780,1"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{default_style}
Style: Watermark,{config.CAPTION_FONT},36,&H99FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,40,40,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]

    if watermark:
        lines.append(f"Dialogue: 0,0:00:00.00,0:59:00.00,Watermark,,0,0,0,,{watermark}\n")

    for g in _group_words(words, chunk_size=3):
        for i, w in enumerate(g):
            start = w.start + time_offset
            end = (g[i + 1].start if i + 1 < len(g) else w.end + 0.05) + time_offset
            text = " ".join((YELLOW if j == i else WHITE) + x.text.upper() for j, x in enumerate(g))
            start_str = _format_timestamp(start)
            end_str = _format_timestamp(end)
            lines.append(f"Dialogue: 1,{start_str},{end_str},Default,,0,0,0,,{POP}{text}\n")

    with open(out_ass_path, "w", encoding="utf-8") as f:
        f.writelines(lines)
