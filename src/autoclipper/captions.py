"""Caption generator module for AutoClipper.

Generates dynamic word-by-word animated ASS subtitles with yellow karaoke highlights,
scale pops, and platform safe-zone margins (1080x1920 layout).
Governed by PLAN.md §6.11 and RENDER_PIPELINE.md §4.
"""

import logging
from pathlib import Path
from autoclipper.models import Word
from autoclipper.safety import ass_escape

logger = logging.getLogger(__name__)

ASS_HEADER_TEMPLATE = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Cap,{font_name},{font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,6,2,2,90,90,480,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""


def format_ass_time(seconds: float) -> str:
    """Format floating seconds into ASS timestamp format: H:MM:SS.cs."""
    sec = max(0.0, float(seconds))
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    secs = int(sec % 60)
    centis = int(round((sec - int(sec)) * 100)) % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def generate_ass(
    words: list[Word],
    t0: float,
    out_path: Path | str,
    font_name: str = "Montserrat ExtraBold",
    font_size: int = 78,
) -> Path:
    """Generate word-by-word highlighted .ass subtitle script."""
    target_path = Path(out_path).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    header = ASS_HEADER_TEMPLATE.format(font_name=font_name, font_size=font_size)

    # Shift words relative to cut start t0
    rel_words: list[Word] = []
    for w in words:
        if w.e <= t0:
            continue
        rel_s = max(0.0, w.s - t0)
        rel_e = max(0.0, w.e - t0)
        safe_text = ass_escape(w.w)
        if safe_text:
            rel_words.append(Word(w=safe_text, s=rel_s, e=rel_e))

    dialogues: list[str] = []

    # Group into 2-3 word display chunks
    chunks: list[list[Word]] = []
    cur_chunk: list[Word] = []
    for w in rel_words:
        cur_chunk.append(w)
        if len(cur_chunk) >= 3 or w.w.endswith((".", "?", "!")):
            chunks.append(cur_chunk)
            cur_chunk = []
    if cur_chunk:
        chunks.append(cur_chunk)

    # Generate dialogue event for each word within its chunk
    for chunk in chunks:
        for active_idx, active_word in enumerate(chunk):
            start_str = format_ass_time(active_word.s)
            end_str = format_ass_time(active_word.e)

            # Assemble chunk text with active word highlighted
            parts: list[str] = []
            for idx, word_token in enumerate(chunk):
                if idx == active_idx:
                    parts.append(
                        r"{\c&H0000FFFF&\fscx115\fscy115\t(0,80,\fscx100\fscy100)}"
                        + word_token.w
                        + r"{\c&H00FFFFFF&}"
                    )
                else:
                    parts.append(word_token.w)

            chunk_text = " ".join(parts)
            line = f"Dialogue: 0,{start_str},{end_str},Cap,,0,0,0,,{chunk_text}"
            dialogues.append(line)

    full_ass = header + "\n".join(dialogues) + "\n"
    target_path.write_text(full_ass, encoding="utf-8")
    return target_path
