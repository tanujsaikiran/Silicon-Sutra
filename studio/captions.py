"""ASS subtitle and headline composition with measured, mobile-safe wrapping."""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

import config
from studio.util import clamp

FONT_DIR = config.STUDIO_FONTS
BOLD_FONT = FONT_DIR / "Inter-Bold.ttf"
SEMI_FONT = FONT_DIR / "Inter-SemiBold.ttf"
MEDIUM_FONT = FONT_DIR / "Inter-Medium.ttf"
FONT_FAMILY = "Inter"
DISPLAY_FONT_FAMILY = "Space Grotesk" if (FONT_DIR / "SpaceGrotesk-Bold.ttf").exists() else FONT_FAMILY

WHITE = "&H00FFFFFF&"
YELLOW = "&H0026D4FF&"   # ASS colours are BGR: #FFD426
CYAN = "&H00EED322&"     # #22D3EE
MUTED = "&H00C4A08E&"    # #8EA0C4
DARK = "&H00101014&"


@lru_cache(maxsize=8)
def _measure_font(size: int) -> ImageFont.FreeTypeFont:
    path = BOLD_FONT if BOLD_FONT.exists() else SEMI_FONT
    if not path.exists():
        return ImageFont.load_default()
    return ImageFont.truetype(str(path), max(8, int(size)))


_DRAW = ImageDraw.Draw(Image.new("RGB", (8, 8)))


def _measure(text: str, size: int) -> float:
    return float(_DRAW.textlength(text, font=_measure_font(size)))


def _clean(text: Any) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    value = value.replace("{", "(").replace("}", ")").replace("\\", "/")
    return value


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total_cs = int(round(seconds * 100))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _wrap_indices(tokens: list[str], size: int, max_width: float) -> list[list[int]]:
    lines: list[list[int]] = []
    current: list[int] = []
    current_text = ""
    for index, token in enumerate(tokens):
        candidate = f"{current_text} {token}".strip()
        if current and _measure(candidate, size) > max_width:
            lines.append(current)
            current = [index]
            current_text = token
        else:
            current.append(index)
            current_text = candidate
    if current:
        lines.append(current)
    return lines


def _layout_chunk(chunk: list[dict[str, Any]], max_width: float, start_size: int, min_size: int) -> list[dict[str, Any]] | None:
    """Return one or more layouts that keep every caption to at most 2 lines."""
    tokens = [_clean(word.get("word")) or "…" for word in chunk]
    for size in range(start_size, min_size - 1, -2):
        lines = _wrap_indices(tokens, size, max_width)
        if len(lines) <= 2:
            max_line = max((_measure(" ".join(tokens[i] for i in line), size) for line in lines), default=0.0)
            return [
                {
                    "words": chunk,
                    "tokens": tokens,
                    "line_indices": lines,
                    "size": size,
                    "max_line": max_line,
                }
            ]
    if len(chunk) <= 1:
        return None
    mid = max(1, len(chunk) // 2)
    left = _layout_chunk(chunk[:mid], max_width, start_size, min_size)
    right = _layout_chunk(chunk[mid:], max_width, start_size, min_size)
    if left is None or right is None:
        return None
    return left + right


def _group_words(words: list[dict[str, Any]], portrait: bool) -> list[list[dict[str, Any]]]:
    if not words:
        return []
    max_words = 4 if portrait else 7
    max_chars = 26 if portrait else 46
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    length = 0
    for word in words:
        token = _clean(word.get("word"))
        if not token:
            continue
        added = len(token) + (1 if current else 0)
        if current and (len(current) >= max_words or length + added > max_chars):
            groups.append(current)
            current = [word]
            length = len(token)
        else:
            current.append(word)
            length += added
        if re.search(r"[.!?]$", token):
            groups.append(current)
            current = []
            length = 0
        elif len(current) >= 2 and re.search(r"[,;:—]$", token):
            groups.append(current)
            current = []
            length = 0
    if current:
        groups.append(current)
    return groups


def _estimated_words(narration: str, duration: float) -> list[dict[str, Any]]:
    tokens = _clean(narration).split()
    if not tokens or duration <= 0:
        return []
    weights = [max(1.0, len(token)) + (0.8 if re.search(r"[.!?]$", token) else 0.0) for token in tokens]
    total = sum(weights) or 1.0
    cursor = 0.0
    result: list[dict[str, Any]] = []
    for token, weight in zip(tokens, weights):
        span = duration * weight / total
        result.append({"start": cursor, "end": cursor + span, "word": token})
        cursor += span
    return result


def _normalise_words(words: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for word in words:
        token = _clean(word.get("word"))
        if not token:
            continue
        try:
            start = float(word.get("start") or 0.0)
            end = float(word.get("end") or start)
        except (TypeError, ValueError):
            continue
        cleaned.append({"start": max(0.0, start), "end": max(start, end), "word": token})
    cleaned.sort(key=lambda item: item["start"])
    # If timings are unusable, fall back to a proportional estimate.
    if not cleaned or cleaned[-1]["end"] > duration + 3.0 or cleaned[-1]["start"] > duration + 1.0:
        return []
    return cleaned


def _styled_line(layout: dict[str, Any], line: list[int], active_index: int) -> str:
    tokens = layout["tokens"]
    parts: list[str] = []
    for token_index in line:
        token = tokens[token_index]
        if token_index == active_index:
            parts.append(f"{{\\c{YELLOW}}}{token}{{\\c{WHITE}}}")
        else:
            parts.append(token)
    return " ".join(parts)


def build_scene_ass(
    scene: dict[str, Any],
    words: list[dict[str, Any]],
    *,
    path: Path,
    width: int,
    height: int,
    duration: float,
    portrait: bool,
    index: int = 0,
    total: int = 1,
    channel: str = "Silicon Sutra",
    source_line: str = "",
    visual_line: str = "",
) -> dict[str, Any]:
    """Create a single ASS file with animated headline, word-synced captions,
    kicker, counter and credits. Returns measured layout metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    margin = 60 if portrait else 72
    max_text_width = width - margin * 2
    headline_text = _clean(scene.get("caption") or scene.get("headline") or scene.get("primary_search_query") or "Tech Brief")
    narration = _clean(scene.get("narration") or "")
    emphasis = {
        re.sub(r"[^a-z0-9]", "", str(word).lower())
        for word in scene.get("emphasis_words") or []
        if str(word).strip()
    }

    # --- Headline fit -------------------------------------------------------
    headline_start = 82 if portrait else 62
    headline_min = 52 if portrait else 40
    headline_size = headline_start
    headline_lines: list[str] = []
    while headline_size >= headline_min:
        lines = _wrap_indices(headline_text.split(), headline_size, max_text_width)
        if len(lines) <= 2:
            headline_lines = [" ".join(headline_text.split()[i] for i in line) for line in lines]
            break
        headline_size -= 4
    if not headline_lines:
        headline_size = headline_min
        tokens = headline_text.split()
        headline_lines = [" ".join(tokens[: len(tokens) // 2 + 1]), " ".join(tokens[len(tokens) // 2 + 1 :])][:2]
        headline_lines = [line for line in headline_lines if line.strip()]
    # Inline emphasis colour inside the headline (first match only).
    styled_headline_lines: list[str] = []
    emphasised = False
    for line in headline_lines:
        if not emphasised:
            out_tokens: list[str] = []
            for token in line.split():
                clean = re.sub(r"[^a-z0-9]", "", token.lower())
                if clean and clean in emphasis:
                    out_tokens.append(f"{{\\c{CYAN}}}{token}{{\\c{WHITE}}}")
                    emphasised = True
                else:
                    out_tokens.append(token)
            styled_headline_lines.append(" ".join(out_tokens))
        else:
            styled_headline_lines.append(line)
    headline_y = 196 if portrait else 146
    kicker_y = headline_y - 46
    kicker_text = scene.get("chapter") or "TECH INTELLIGENCE"
    if scene.get("visual_type") in {"chart"}:
        kicker_text = "DATA BRIEF"
    elif scene.get("visual_type") in {"map"}:
        kicker_text = "LOCATION CONTEXT"

    # --- Caption chunks -----------------------------------------------------
    caption_y = 1536 if portrait else 994
    words = _normalise_words(words, duration) or _estimated_words(narration, duration)
    groups = _group_words(words, portrait)
    caption_start = 64 if portrait else 48
    caption_min = 46 if portrait else 34
    layouts: list[dict[str, Any]] = []
    for group in groups:
        laid = _layout_chunk(group, max_text_width, caption_start, caption_min)
        if laid:
            layouts.extend(laid)
        else:
            layouts.append(
                {
                    "words": group,
                    "tokens": [_clean(w["word"]) or "…" for w in group],
                    "line_indices": [[i] for i in range(len(group))],
                    "size": caption_min,
                    "max_line": max(_measure(_clean(w["word"]), caption_min) for w in group),
                }
            )

    max_caption_width = max((layout["max_line"] for layout in layouts), default=0.0)
    overflow = bool(max_caption_width > max_text_width + 2)
    caption_sizes = sorted({layout["size"] for layout in layouts})
    caption_font_size = caption_sizes[-1] if caption_sizes else caption_start

    # --- ASS file -----------------------------------------------------------
    style_lines = [
        "[Script Info]",
        f"Title: {channel} — {scene.get('scene_id', 'scene')}",
        "ScriptType: v4.00+",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Kicker,{FONT_FAMILY},24,&H00EED322,&H00EED322,&H00101014,&H80000000,-1,0,0,0,100,100,1,0,1,2,1,7,60,60,60,1",
        f"Style: Headline,{DISPLAY_FONT_FAMILY},{headline_size},&H00FFFFFF,&H00FFFFFF,&H00101014,&H90000000,-1,0,0,0,100,100,0,0,1,4,2,7,60,60,60,1",
        f"Style: Caption,{FONT_FAMILY},{caption_font_size},&H00FFFFFF,&H00FFFFFF,&H00101014,&H90000000,-1,0,0,0,100,100,0,0,1,{5 if portrait else 4},2,2,60,60,60,1",
        f"Style: Stat,{DISPLAY_FONT_FAMILY},{42 if portrait else 30},&H00FFFFFF,&H00FFFFFF,&H00101014,&H90000000,-1,0,0,0,100,100,0,0,3,10,0,7,60,60,60,1",
        f"Style: LowerThird,{FONT_FAMILY},{30 if portrait else 24},&H00FFFFFF,&H00FFFFFF,&H00101014,&HE6101014,-1,0,0,0,100,100,0,0,3,14,0,7,60,60,60,1",
        f"Style: Meta,{FONT_FAMILY},20,&H00C4A08E,&H00C4A08E,&H00101014,&H80000000,0,0,0,0,100,100,0,0,1,2,1,1,60,60,60,1",
        f"Style: Counter,{FONT_FAMILY},26,&H00FFFFFF,&H00FFFFFF,&H00101014,&H80000000,-1,0,0,0,100,100,0,0,1,2,1,9,60,60,60,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events: list[str] = []

    def add_event(start: float, end: float, style: str, text: str, layer: int = 0) -> None:
        if end <= start:
            return
        events.append(
            f"Dialogue: {layer},{_ass_time(start)},{_ass_time(end)},{style},,0,0,0,,{text}"
        )

    # Kicker + headline reveal (fade in, slight rise, fade out at scene end).
    scene_out = max(0.5, duration - 0.32)
    add_event(
        0.12,
        min(duration, scene_out + 0.2),
        "Kicker",
        f"{{\\an7\\pos({margin},{kicker_y})\\fad(170,160)}}{{\\c{CYAN}\\b1}}●{{\\b0\\c{MUTED}}}  {kicker_text.upper()}",
    )
    headline_join = "\\N".join(styled_headline_lines)
    add_event(
        0.16,
        max(0.3, scene_out),
        "Headline",
        f"{{\\an7\\move({margin},{headline_y + 16},{margin},{headline_y},0,420)\\fad(230,190)}}{headline_join}",
        layer=1,
    )

    lower_third = scene.get("editorial_lower_third")
    has_lower_third = False
    if isinstance(lower_third, dict):
        lower_label = _clean(lower_third.get("label")).upper()[:28]
        lower_title = _clean(lower_third.get("title"))[:64]
        if lower_label and lower_title:
            has_lower_third = True
            title_size = 36 if portrait else 28
            while title_size > (24 if portrait else 20) and _measure(lower_title, title_size) > max_text_width - 36:
                title_size -= 2
            lower_y = int(height * (0.63 if portrait else 0.72))
            lower_end = min(max(0.9, duration - 0.22), 4.8)
            lower_text = (
                f"{{\\an7\\move({margin - 18},{lower_y},{margin},{lower_y},0,320)\\fad(180,220)}}"
                f"{{\\fs{18 if portrait else 15}\\c{CYAN}\\b1}}{lower_label}"
                f"\\N{{\\fs{title_size}\\c{WHITE}}}{lower_title}"
            )
            add_event(0.35, min(duration, lower_end), "LowerThird", lower_text, layer=1)

    # Captions: one event per spoken word, active word highlighted.
    if layouts:
        flat: list[tuple[dict[str, Any], int]] = []
        for layout in layouts:
            for word_index, word in enumerate(layout["words"]):
                flat.append((layout, word_index))
        starts = [item[0]["words"][item[1]]["start"] for item in flat]
        for flat_index, (layout, word_index) in enumerate(flat):
            word = layout["words"][word_index]
            start = max(0.0, float(word["start"]))
            if flat_index + 1 < len(flat):
                end = max(start + 0.04, float(starts[flat_index + 1]))
            else:
                end = min(duration, max(start + 0.2, float(word.get("end") or start) + 0.25))
            # Avoid lingering on a long silence at a chunk boundary.
            next_is_new_chunk = flat_index + 1 < len(flat) and flat[flat_index + 1][0] is not layout
            if next_is_new_chunk:
                next_start = float(starts[flat_index + 1])
                if next_start - float(word.get("end") or start) > 0.55:
                    end = min(end, float(word.get("end") or start) + 0.4)
            if end <= start:
                continue
            size = layout["size"]
            lines: list[str] = []
            for line in layout["line_indices"]:
                lines.append(_styled_line(layout, line, word_index))
            text = "\\N".join(lines)
            active_tag = f"{{\\an2\\pos({width // 2},{caption_y})\\fs{size}}}"
            add_event(start, end, "Caption", active_tag + text, layer=2)

    chart_data = scene.get("chart_data") or []
    if chart_data and scene.get("source_refs"):
        spoken = {
            re.sub(r"[^a-z0-9]", "", str(word.get("word") or "").casefold()): float(word.get("start") or 0.0)
            for word in words
        }
        stat_y = int(height * ((0.725 if has_lower_third else 0.69) if portrait else (0.60 if has_lower_third else 0.73)))
        stat_gap = 62 if portrait else 48
        stat_size = 42 if portrait else 30
        for stat_index, row in enumerate(chart_data[:3]):
            if not isinstance(row, dict):
                continue
            label = _clean(row.get("label"))
            value = _clean(row.get("value"))
            if not label or not value:
                continue
            words_to_match = [
                re.sub(r"[^a-z0-9]", "", token.casefold())
                for token in f"{label} {value}".split()
            ]
            anchors = [spoken[token] for token in words_to_match if token in spoken]
            start = max(0.0, min(anchors) - 0.12) if anchors else min(0.7 + stat_index * 0.45, duration * 0.35)
            end = min(duration, max(start + 1.25, 2.8))
            y = stat_y + stat_index * stat_gap
            text = f"{{\\an7\\pos({margin},{y})\\fs{stat_size}\\fad(180,220)\\t(0,240,\\fscx104\\fscy104)}}{label.upper()}  {{\\c{CYAN}\\b1}}{value}{{\\c{WHITE}\\b0}}"
            add_event(start, end, "Stat", text, layer=2)

    # Credits (a single quiet line at the bottom, clear of captions).
    credit_y = height - 82 if portrait else height - 58
    if source_line:
        add_event(
            0.2,
            duration,
            "Meta",
            f"{{\\an1\\pos({margin},{credit_y})\\fad(220,160)}}{_clean(source_line)[:60]}",
        )
    if visual_line:
        add_event(
            0.2,
            duration,
            "Meta",
            f"{{\\an3\\pos({width - margin},{credit_y})\\fad(220,160)}}{_clean(visual_line)[:52]}",
        )
    add_event(
        0.1,
        duration,
        "Counter",
        f"{{\\an9\\pos({width - margin},48)\\fad(160,120)}}{{\\c{WHITE}}}{index + 1:02d}{{\\c{MUTED}}} / {total:02d}",
    )

    path.write_text("\n".join(style_lines + events) + "\n", encoding="utf-8")
    return {
        "ass_path": str(path),
        "overflow": overflow,
        "caption_lines": max((len(layout["line_indices"]) for layout in layouts), default=0),
        "caption_font_sizes": caption_sizes,
        "max_caption_width": round(max_caption_width, 1),
        "max_allowed_width": max_text_width,
        "headline_lines": len(headline_lines),
        "headline_size": headline_size,
        "caption_count": len(layouts),
        "caption_events": len([e for e in events if ",Caption," in e]),
        "caption_y": caption_y,
    }
