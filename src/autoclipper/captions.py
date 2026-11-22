"""Caption generator module for AutoClipper.

Generates dynamic word-by-word animated ASS subtitles with customizable style templates,
karaoke highlights, scale pops, and platform safe-zone margins.
Governed by PLAN.md §6.11, §4.3, and Phase 3 Task 3.3.
"""

from __future__ import annotations

import logging
from pathlib import Path

from autoclipper.caption_styles import CaptionStyle, get_caption_style
from autoclipper.models import Word
from autoclipper.safety import ass_escape

logger = logging.getLogger(__name__)

ASS_HEADER_TEMPLATE = """[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Cap,{font_name},{font_size},{primary_color},{highlight_color},{outline_color},{shadow_color},{bold_val},0,0,0,100,100,0,0,1,{outline},{shadow},{alignment},{margin_l},{margin_r},{margin_v},1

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
    font_name: str | None = None,
    font_size: int | None = None,
    aspect_ratio: str = "9:16",
    is_stacked: bool = False,
    style: CaptionStyle | str | None = None,
    enable_keyword_highlights: bool = False,
    enable_emojis: bool = False,
) -> Path:
    """Generate word-by-word highlighted .ass subtitle script adapted to platform aspect ratio and chosen style."""
    target_path = Path(out_path).resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Resolve style template
    if isinstance(style, CaptionStyle):
        st = style
    elif isinstance(style, str) and style.strip():
        st = get_caption_style(style.strip())
    else:
        st = get_caption_style("karaoke")

    active_font = font_name or st.font_name
    if words and not font_name:
        sample_text = " ".join(w.w for w in words[:15])
        from autoclipper.multilingual import ScriptType, resolve_font_for_text

        resolved_font, script = resolve_font_for_text(sample_text, default_font=st.font_name)
        if script != ScriptType.LATIN:
            active_font = resolved_font
    primary_color = st.primary_color
    highlight_color = st.highlight_color
    outline_color = st.outline_color
    shadow_color = st.shadow_color
    bold_val = -1 if st.bold else 0
    outline = st.outline_width
    shadow = st.shadow_depth
    alignment = st.alignment

    # 2. Geometry per aspect ratio
    if aspect_ratio == "16:9":
        play_res_x, play_res_y = 1920, 1080
    elif aspect_ratio == "1:1":
        play_res_x, play_res_y = 1080, 1080
    elif aspect_ratio == "4:5":
        play_res_x, play_res_y = 1080, 1350
    else:
        play_res_x, play_res_y = 1080, 1920

    sz_margin_v, sz_margin_h, sz_font_size = st.resolve_geometry(aspect_ratio, is_stacked=is_stacked)
    calc_font_size = font_size or sz_font_size
    margin_l = sz_margin_h
    margin_r = sz_margin_h
    margin_v = sz_margin_v

    header = ASS_HEADER_TEMPLATE.format(
        play_res_x=play_res_x,
        play_res_y=play_res_y,
        font_name=active_font,
        font_size=calc_font_size,
        primary_color=primary_color,
        highlight_color=highlight_color,
        outline_color=outline_color,
        shadow_color=shadow_color,
        bold_val=bold_val,
        outline=outline,
        shadow=shadow,
        alignment=alignment,
        margin_l=margin_l,
        margin_r=margin_r,
        margin_v=margin_v,
    )

    # 3. Shift words relative to cut start t0
    rel_words: list[Word] = []
    for w in words:
        if w.e <= t0:
            continue
        rel_s = max(0.0, w.s - t0)
        rel_e = max(0.0, w.e - t0)
        display_text = w.w.upper() if (style is not None and st.uppercase) else w.w
        safe_text = ass_escape(display_text)
        if safe_text:
            rel_words.append(Word(w=safe_text, s=rel_s, e=rel_e))

    dialogues: list[str] = []

    # 4. Group into 2-3 word display chunks
    chunks: list[list[Word]] = []
    cur_chunk: list[Word] = []
    for w in rel_words:
        cur_chunk.append(w)
        if len(cur_chunk) >= 3 or w.w.endswith((".", "?", "!")):
            chunks.append(cur_chunk)
            cur_chunk = []
    if cur_chunk:
        chunks.append(cur_chunk)

    # Clean colors for inline override tags (strip leading '&H' and trailing '&' if present)
    clean_hl = highlight_color.replace("&H", "").replace("&", "")
    clean_prim = primary_color.replace("&H", "").replace("&", "")

    emoji_table = None
    if enable_emojis:
        from autoclipper.highlighting import load_emoji_table

        emoji_table = load_emoji_table()

    # 5. Generate dialogue event for each word within its chunk
    for chunk in chunks:
        chunk_keywords: set[str] = set()
        if enable_keyword_highlights:
            from autoclipper.highlighting import extract_keywords_heuristic

            chunk_keywords = extract_keywords_heuristic(chunk, max_keywords=2, emoji_table=emoji_table)

        for active_idx, active_word in enumerate(chunk):
            start_str = format_ass_time(active_word.s)
            end_str = format_ass_time(active_word.e)

            # Assemble chunk text with active word highlighted
            parts: list[str] = []
            for idx, word_token in enumerate(chunk):
                raw_w = word_token.w
                clean_w = raw_w.strip(".,!?:;\"'()[]{}").lower()
                is_kw = clean_w in chunk_keywords

                suffix = ""
                if enable_emojis and emoji_table and is_kw:
                    from autoclipper.highlighting import lookup_emoji

                    em = lookup_emoji(clean_w, emoji_table)
                    if em:
                        suffix = f" {em}"

                display_w = raw_w + suffix

                if idx == active_idx:
                    parts.append(
                        rf"{{\c&H{clean_hl}&\fscx115\fscy115\t(0,80,\fscx100\fscy100)}}"
                        + display_w
                        + rf"{{\c&H{clean_prim}&}}"
                    )
                elif is_kw:
                    parts.append(rf"{{\c&H{clean_hl}&\b1}}" + display_w + rf"{{\c&H{clean_prim}&\b0}}")
                else:
                    parts.append(raw_w)

            chunk_text = " ".join(parts)
            line = f"Dialogue: 0,{start_str},{end_str},Cap,,0,0,0,,{chunk_text}"
            dialogues.append(line)

    full_ass = header + "\n".join(dialogues) + "\n"
    target_path.write_text(full_ass, encoding="utf-8")
    return target_path
