"""Pillow graphics for the cinematic renderer and visual fallbacks.

Everything here is original artwork: gradients, grids, diagrams, charts and
brand frames. It never fabricates a real person, product, event or news photo.
"""

from __future__ import annotations

import math
import random
import re
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import config
from studio.util import clamp

NAVY = (6, 10, 19)
NAVY_2 = (10, 18, 34)
PANEL = (13, 22, 40)
BLUE = (46, 123, 255)
CYAN = (34, 211, 238)
YELLOW = (255, 212, 38)
TEXT = (232, 238, 255)
MUTED = (142, 160, 196)
DIM = (96, 114, 146)
RED = (251, 113, 133)
GREEN = (52, 211, 153)

_FONT_SPECS: dict[str, list[tuple[str, int]]] = {
    "heavy": [
        ("/System/Library/Fonts/Avenir Next.ttc", 8),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 9),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf", 0),
    ],
    "bold": [
        ("/System/Library/Fonts/Avenir Next.ttc", 0),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf", 0),
    ],
    "demi": [
        ("/System/Library/Fonts/Avenir Next.ttc", 2),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 10),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ],
    "medium": [
        ("/System/Library/Fonts/Avenir Next.ttc", 5),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ],
    "mono": [
        ("/System/Library/Fonts/Menlo.ttc", 1),
        ("/System/Library/Fonts/SFNSMono.ttf", 0),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 0),
    ],
}

_FONT_CACHE: dict[tuple[str, int], ImageFont.ImageFont] = {}


def load_font(style: str, size: int) -> ImageFont.ImageFont:
    key = (style, max(8, int(size)))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    font: ImageFont.ImageFont | None = None
    if config.FONT_PATH and Path(config.FONT_PATH).is_file() and style != "mono":
        try:
            font = ImageFont.truetype(config.FONT_PATH, key[1])
        except OSError:
            font = None
    if font is None:
        for path, index in _FONT_SPECS.get(style, _FONT_SPECS["bold"]):
            if path and Path(path).is_file():
                try:
                    font = ImageFont.truetype(path, key[1], index=index)
                    break
                except OSError:
                    continue
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in str(text or "").split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _vertical_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> np.ndarray:
    t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    top_arr = np.array(top, dtype=np.float32)[None, None, :]
    bottom_arr = np.array(bottom, dtype=np.float32)[None, None, :]
    row = top_arr * (1 - t) + bottom_arr * t
    return np.repeat(row, width, axis=1)


def _add_glow(arr: np.ndarray, cx: float, cy: float, radius: float, color: tuple[int, int, int], intensity: float) -> None:
    height, width = arr.shape[:2]
    step = 3
    yy, xx = np.mgrid[0:height:step, 0:width:step].astype(np.float32)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    glow = np.exp(-((dist / max(1.0, radius)) ** 2) * 2.2) * intensity
    glow = np.repeat(np.repeat(glow, step, axis=0), step, axis=1)[:height, :width]
    color_arr = np.array(color, dtype=np.float32)[None, None, :]
    arr += glow[:, :, None] * color_arr


def base_canvas(width: int, height: int, *, seed: int = 1, glow: bool = True) -> Image.Image:
    arr = _vertical_gradient(width, height, (7, 12, 24), (3, 6, 13))
    if glow:
        _add_glow(arr, width * 0.78, height * 0.18, width * 0.65, BLUE, 0.16)
        _add_glow(arr, width * 0.12, height * 0.78, width * 0.55, CYAN, 0.08)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    image = Image.fromarray(arr, "RGB").convert("RGBA")

    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step = 72
    for x in range(0, width, step):
        draw.line((x, 0, x, height), fill=(120, 165, 255, 12), width=1)
    for y in range(0, height, step):
        draw.line((0, y, width, y), fill=(120, 165, 255, 12), width=1)
    # Corner brackets.
    margin = 44
    length = 26
    for x0, y0, dx, dy in (
        (margin, margin, length, length),
        (width - margin, margin, -length, length),
        (margin, height - margin, length, -length),
        (width - margin, height - margin, -length, -length),
    ):
        draw.line((x0, y0, x0 + dx, y0), fill=(120, 190, 255, 55), width=2)
        draw.line((x0, y0, x0, y0 + dy), fill=(120, 190, 255, 55), width=2)
    # Registration marks.
    rng = random.Random(seed)
    for _ in range(8):
        x = rng.randint(70, width - 70)
        y = rng.randint(70, height - 70)
        draw.line((x - 5, y, x + 5, y), fill=(120, 190, 255, 40), width=1)
        draw.line((x, y - 5, x, y + 5), fill=(120, 190, 255, 40), width=1)
    return Image.alpha_composite(image, layer)


def _label(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, color: tuple[int, int, int] = MUTED, size: int = 22) -> None:
    font = load_font("mono", size)
    draw.text((x, y), text.upper(), font=font, fill=color)


def _chip(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, *, fill: tuple[int, int, int] = YELLOW, ink: tuple[int, int, int] = NAVY, size: int = 20) -> int:
    font = load_font("mono", size)
    width = int(draw.textlength(text.upper(), font=font)) + 34
    draw.rounded_rectangle((x, y, x + width, y + size + 18), radius=(size + 18) // 2, fill=fill)
    draw.text((x + 17, y + 9), text.upper(), font=font, fill=ink)
    return width


def _footer(draw: ImageDraw.ImageDraw, width: int, height: int, left: str, right: str = "SILICON SUTRA") -> None:
    font = load_font("mono", 20)
    draw.line((56, height - 92, width - 56, height - 92), fill=(140, 175, 230, 36), width=1)
    draw.text((56, height - 72), left.upper()[:60], font=font, fill=DIM)
    tw = draw.textlength(right.upper(), font=font)
    draw.text((width - 56 - tw, height - 72), right.upper(), font=font, fill=DIM)


def _brand(draw: ImageDraw.ImageDraw, x: int, y: int, size: int = 30) -> None:
    heavy = load_font("heavy", size)
    draw.rounded_rectangle((x, y + 4, x + 10, y + size - 2), radius=3, fill=YELLOW)
    draw.text((x + 22, y - 2), "SILICON", font=heavy, fill=TEXT)
    first_w = draw.textlength("SILICON ", font=heavy)
    draw.text((x + 22 + first_w, y - 2), "SUTRA", font=load_font("medium", size), fill=CYAN)


def make_gradient_overlay(path: Path, width: int, height: int) -> None:
    """Transparent top/bottom scrims that keep text readable on any footage."""
    arr = np.zeros((height, width, 4), dtype=np.uint8)
    y = np.arange(height, dtype=np.float32)[:, None]
    top = np.clip(1.0 - y / (height * 0.38), 0, 1) ** 1.6
    bottom = np.clip((y - height * 0.48) / (height * 0.52), 0, 1) ** 1.5
    alpha = np.clip(top * 0.82 + bottom * 0.94, 0, 0.94)
    arr[:, :, 0] = 3
    arr[:, :, 1] = 6
    arr[:, :, 2] = 13
    arr[:, :, 3] = (alpha * 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, "RGBA").save(path)


def make_brand_overlay(path: Path, width: int, height: int) -> None:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    _brand(draw, 56, 54, 30 if width >= 1000 else 24)
    # Top hairline + cyan tick.
    draw.line((56, 112, width - 56, 112), fill=(140, 175, 230, 36), width=1)
    draw.rectangle((56, 110, 156, 114), fill=CYAN)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def _blend(fg: tuple[int, int, int], bg: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    """Opaque colour mixed toward the background (keeps PNGs fully opaque)."""
    t = clamp(amount, 0.0, 1.0)
    return tuple(int(round(bg[i] + (fg[i] - bg[i]) * t)) for i in range(3))


def _band(width: int, height: int) -> tuple[int, int, int]:
    """Safe artwork region between the headline block and the caption block."""
    if height > width:
        return 60, 430, 1320
    return 72, 330, 900


def _fit_text(draw: ImageDraw.ImageDraw, text: str, style: str, size: int, max_width: float, min_size: int = 16) -> tuple[str, ImageFont.ImageFont]:
    label = str(text or "").strip()
    current = max(min_size, int(size))
    font = load_font(style, current)
    while current > min_size and draw.textlength(label, font=font) > max_width:
        current -= 2
        font = load_font(style, current)
    if draw.textlength(label, font=font) > max_width:
        while len(label) > 3 and draw.textlength(label + "…", font=font) > max_width:
            label = label[:-1]
        label = label.rstrip() + "…"
    return label, font


def make_fallback_graphic(
    scene: dict[str, Any],
    path: Path,
    width: int = 1080,
    height: int = 1920,
    *,
    ai_generated: bool = False,
) -> Path:
    """Abstract, editorial artwork for the safe band of the frame.

    The renderer lays the brand, kicker, animated headline, word-synced
    captions and credits over the full-bleed visual, so this artwork never
    repeats the title or description text.
    """
    seed = sum(ord(ch) for ch in str(scene.get("caption") or scene.get("scene_id") or "s")) + len(str(scene.get("narration") or ""))
    image = base_canvas(width, height, seed=seed % 997)
    draw = ImageDraw.Draw(image)
    mx, top, bottom = _band(width, height)
    band_h = bottom - top
    unit = min(width, height) / 1080.0
    rng = random.Random(seed)

    _chip(draw, mx, top, "AI illustration" if ai_generated else "Original graphic", fill=CYAN, ink=NAVY, size=18)

    variant = seed % 3
    if variant == 0:
        # Orbit diagram: concentric arcs and a data constellation.
        cx, cy = width * 0.68, top + band_h * 0.46
        for index, radius in enumerate((110, 170, 230, 290)):
            r = radius * unit
            draw.arc(
                (cx - r, cy - r, cx + r, cy + r),
                start=196 + index * 14,
                end=346 + index * 14,
                fill=_blend(CYAN, NAVY, 0.55 - index * 0.09),
                width=max(2, int(3 * unit)),
            )
        for _ in range(34):
            angle = rng.uniform(0, math.tau)
            radius = rng.uniform(90, 310) * unit
            x = cx + math.cos(angle) * radius
            y = cy + math.sin(angle) * radius
            r = rng.randint(2, 6) * unit
            draw.ellipse((x - r, y - r, x + r, y + r), fill=_blend(CYAN, NAVY, rng.uniform(0.35, 0.9)))
        draw.ellipse((cx - 46 * unit, cy - 46 * unit, cx + 46 * unit, cy + 46 * unit), outline=_blend(CYAN, NAVY, 0.6), width=2)
        draw.ellipse((cx - 22 * unit, cy - 22 * unit, cx + 22 * unit, cy + 22 * unit), fill=YELLOW)
        for index in range(6):
            y = top + band_h * 0.20 + index * 46 * unit
            w = (90 + (index % 3) * 46) * unit
            draw.rounded_rectangle((mx, y, mx + w, y + 6 * unit), radius=3, fill=_blend(BLUE, NAVY, 0.7))
    elif variant == 1:
        # Signal waves sweeping across the band with node markers.
        for index in range(7):
            base_y = top + band_h * (0.26 + index * 0.075)
            amplitude = (18 + (index % 3) * 12) * unit
            pts = []
            for step in range(0, 61):
                t = step / 60.0
                x = mx + (width - 2 * mx) * t
                y = base_y + math.sin(t * math.tau * (1.5 + index * 0.22) + index) * amplitude
                pts.append((x, y))
            color = _blend(YELLOW, NAVY, 0.8) if index == 2 else _blend(CYAN, NAVY, max(0.22, 0.7 - index * 0.07))
            draw.line(pts, fill=color, width=max(2, int(3 * unit)))
        for _ in range(22):
            x = rng.uniform(mx + 30, width - mx - 30)
            y = rng.uniform(top + band_h * 0.18, top + band_h * 0.80)
            r = rng.choice((3, 4, 5, 7)) * unit
            draw.ellipse((x - r, y - r, x + r, y + r), fill=_blend(CYAN, NAVY, 0.8))
        cx, cy = width * 0.5, top + band_h * 0.50
        draw.ellipse((cx - 30 * unit, cy - 30 * unit, cx + 30 * unit, cy + 30 * unit), fill=NAVY_2, outline=YELLOW, width=max(2, int(4 * unit)))
        draw.ellipse((cx - 10 * unit, cy - 10 * unit, cx + 10 * unit, cy + 10 * unit), fill=YELLOW)
    else:
        # Data-tile mosaic with a few lit cells.
        cols, rows = 5, 5
        cell = min((width - 2 * mx) / cols, band_h * 0.66 / rows) * 0.9
        grid_w = cols * cell
        gx = (width - grid_w) / 2
        gy = top + band_h * 0.20
        for row in range(rows):
            for col in range(cols):
                x0 = gx + col * cell
                y0 = gy + row * cell
                lit = rng.random()
                if lit > 0.86:
                    fill = _blend(YELLOW, NAVY, 0.9)
                elif lit > 0.62:
                    fill = _blend(CYAN, NAVY, 0.72)
                elif lit > 0.34:
                    fill = _blend(BLUE, NAVY, 0.6)
                else:
                    fill = (18, 32, 56)
                gap = cell * 0.08
                draw.rounded_rectangle(
                    (x0 + gap, y0 + gap, x0 + cell - gap, y0 + cell - gap),
                    radius=max(4, int(cell * 0.14)),
                    fill=fill,
                )
        cx = gx + grid_w * 0.5
        draw.ellipse((cx - 14 * unit, gy + rows * cell + 24 * unit, cx + 14 * unit, gy + rows * cell + 52 * unit), fill=YELLOW)

    keywords = [str(item) for item in scene.get("keywords") or [] if str(item).strip()]
    if keywords:
        chip_y = bottom - 46
        x = mx
        for keyword in keywords[:4]:
            font = load_font("mono", 19)
            text = keyword.upper()[:22]
            w = int(draw.textlength(text, font=font)) + 30
            if x + w > width - mx:
                break
            draw.rounded_rectangle((x, chip_y, x + w, chip_y + 38), radius=19, fill=(14, 26, 46), outline=_blend(CYAN, NAVY, 0.3), width=1)
            draw.text((x + 15, chip_y + 9), text, font=font, fill=MUTED)
            x += w + 12

    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path, quality=94)
    return path


def _chart_rows(scene: dict[str, Any]) -> list[tuple[str, str, float]]:
    parsed: list[tuple[str, str, float]] = []
    for point in [item for item in (scene.get("chart_data") or []) if isinstance(item, dict)][:5]:
        value_text = str(point.get("value") or "").strip()
        match = re.search(r"[-+]?\d[\d,.]*", value_text)
        number = 0.0
        if match:
            try:
                number = float(match.group(0).replace(",", ""))
            except ValueError:
                number = 0.0
        parsed.append((str(point.get("label") or "").strip(), value_text, number))
    return parsed


def make_chart_graphic(scene: dict[str, Any], path: Path, width: int = 1080, height: int = 1920) -> Path:
    image = base_canvas(width, height, seed=41)
    draw = ImageDraw.Draw(image)
    mx, top, bottom = _band(width, height)
    unit = min(width, height) / 1080.0
    parsed = _chart_rows(scene)
    _label(draw, mx, top, "Source-backed chart" if parsed else "Context graphic", color=CYAN, size=20)
    track_x = mx
    track_w = width - 2 * mx

    if len(parsed) == 1:
        label, value_text, number = parsed[0]
        y = top + 50
        label_font = load_font("demi", 34)
        for line in wrap(draw, label, label_font, int(track_w))[:2]:
            draw.text((mx, y), line, font=label_font, fill=TEXT)
            y += 46
        y += 22
        value_font = load_font("heavy", 128)
        value_line = value_text[:16] or "—"
        while value_font.size > 48 and draw.textlength(value_line, font=value_font) > track_w:
            value_font = load_font("heavy", value_font.size - 8)
        draw.text((mx - 4, y), value_line, font=value_font, fill=CYAN)
        y += value_font.size + 30
        fill_ratio = 0.72 if number else 0.4
        bar_h = 22 * unit
        draw.rounded_rectangle((track_x, y, track_x + track_w, y + bar_h), radius=int(bar_h / 2), fill=(18, 34, 58))
        draw.rounded_rectangle((track_x, y, track_x + track_w * fill_ratio, y + bar_h), radius=int(bar_h / 2), fill=CYAN)
        marker_x = track_x + track_w * fill_ratio
        draw.rounded_rectangle((marker_x - 9 * unit, y - 9 * unit, marker_x + 9 * unit, y + bar_h + 9 * unit), radius=6, fill=YELLOW)
        y += bar_h + 46
        ticks = 24
        draw.line((track_x, y, track_x + track_w, y), fill=(64, 88, 124), width=2)
        for index in range(ticks + 1):
            tx = track_x + track_w * index / ticks
            th = 18 if index % 4 == 0 else 10
            draw.line((tx, y, tx, y + th), fill=(64, 88, 124), width=2)
    elif parsed:
        max_value = max([item[2] for item in parsed] + [1.0])
        row_h = min(130.0, max(74.0, (bottom - top - 160) / len(parsed)))
        y = top + 76
        value_font = load_font("bold", 26)
        label_font = load_font("mono", 20)
        track_bg = (18, 34, 58)
        for label, value_text, number in parsed:
            draw.text((mx, y), str(label)[:34].upper(), font=label_font, fill=MUTED)
            y += 30
            bar_w = track_w - 190
            ratio = max(0.05, number / max_value) if number else 0.3
            draw.rounded_rectangle((mx, y, mx + bar_w, y + 30), radius=15, fill=track_bg)
            draw.rounded_rectangle((mx, y, mx + max(30, bar_w * ratio), y + 30), radius=15, fill=CYAN)
            draw.text((mx + bar_w + 18, y + 1), str(value_text)[:14], font=value_font, fill=TEXT)
            y += row_h
    else:
        for index, label in enumerate(("Reported", "Context", "Impact")):
            y = top + 86 + index * 96
            draw.text((mx, y), label.upper(), font=load_font("mono", 20), fill=MUTED)
            w = int((track_w - 120) * (0.72 - index * 0.16))
            draw.rounded_rectangle((mx, y + 32, mx + w, y + 62), radius=15, fill=_blend(BLUE, NAVY, 0.55 - index * 0.12))
        draw.text((mx, top + 86 + 3 * 96 + 8), "No verified numbers supplied — structural graphic.", font=load_font("medium", 24), fill=DIM)

    note = "Figures as reported by the cited source" if parsed else "No verified figures in the brief"
    draw.text((mx, bottom - 36), note, font=load_font("mono", 19), fill=DIM)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path, quality=94)
    return path


def make_map_graphic(scene: dict[str, Any], path: Path, width: int = 1080, height: int = 1920) -> Path:
    image = base_canvas(width, height, seed=77)
    draw = ImageDraw.Draw(image)
    mx, top, bottom = _band(width, height)
    unit = min(width, height) / 1080.0

    _label(draw, mx, top, "Location context", color=CYAN, size=20)
    location = str(scene.get("location") or scene.get("primary_search_query") or "Location").strip()
    loc_font = load_font("heavy", 54)
    y = top + 38
    for line in wrap(draw, location, loc_font, width - 2 * mx)[:2]:
        draw.text((mx, y), line, font=loc_font, fill=TEXT)
        y += 62

    field_top = y + 30
    field_bottom = bottom - 58
    field_h = max(160, field_bottom - field_top)
    for gx in range(mx + 30, width - mx, 40):
        for gy in range(int(field_top), int(field_bottom), 40):
            size = 3 if (gx + gy) % 80 == 0 else 2
            draw.ellipse((gx - size, gy - size, gx + size, gy + size), fill=_blend(BLUE, NAVY, 0.38))

    cx, cy = width // 2, field_top + field_h * 0.48
    ring_scale = min(1.0, field_h / 820.0)
    for radius in (140, 210, 280, 350):
        r = radius * unit * ring_scale
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=_blend(CYAN, NAVY, 0.36), width=max(2, int(2 * unit)))
    draw.line((mx, cy, width - mx, cy), fill=_blend(CYAN, NAVY, 0.22), width=2)
    draw.line((cx, field_top, cx, field_bottom), fill=_blend(CYAN, NAVY, 0.22), width=2)

    rng = random.Random(sum(ord(ch) for ch in location))
    for _ in range(5):
        angle = rng.uniform(0, math.tau)
        dist = rng.uniform(0.5, 0.95) * min(field_h * 0.46, 320 * unit)
        nx, ny = cx + math.cos(angle) * dist, cy + math.sin(angle) * dist * 0.78
        draw.line((cx, cy, nx, ny), fill=_blend(CYAN, NAVY, 0.32), width=2)
        node_r = 7 * unit
        draw.ellipse((nx - node_r, ny - node_r, nx + node_r, ny + node_r), fill=_blend(CYAN, NAVY, 0.85))

    pin_r = 20 * unit
    draw.ellipse((cx - pin_r * 2.4, cy - pin_r * 2.4, cx + pin_r * 2.4, cy + pin_r * 2.4), outline=_blend(YELLOW, NAVY, 0.6), width=max(2, int(3 * unit)))
    draw.polygon([(cx, cy + pin_r * 2.8), (cx - pin_r * 0.9, cy + pin_r * 1.1), (cx + pin_r * 0.9, cy + pin_r * 1.1)], fill=YELLOW)
    draw.ellipse((cx - pin_r, cy - pin_r, cx + pin_r, cy + pin_r), fill=YELLOW)
    draw.ellipse((cx - pin_r * 0.4, cy - pin_r * 0.4, cx + pin_r * 0.4, cy + pin_r * 0.4), fill=NAVY)

    draw.text((mx, bottom - 36), "Stylised locator graphic — not a survey map", font=load_font("mono", 19), fill=DIM)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path, quality=94)
    return path


def make_diagram_graphic(scene: dict[str, Any], path: Path, width: int = 1080, height: int = 1920) -> Path:
    image = base_canvas(width, height, seed=93)
    draw = ImageDraw.Draw(image)
    mx, top, bottom = _band(width, height)
    unit = min(width, height) / 1080.0

    _label(draw, mx, top, "How it connects", color=CYAN, size=20)
    nodes = [str(item).strip() for item in scene.get("keywords") or [] if str(item).strip()][:4]
    if len(nodes) < 2:
        nodes = ["Input", "Signal", "Model", "Output"]
    count = len(nodes)
    area_top = top + 66
    area_bottom = bottom - 26
    gap = (area_bottom - area_top) / count
    node_h = max(52.0, min(96.0, gap * 0.62))
    node_w = min(width - 2 * mx - 40, 660)
    cx = width // 2
    node_font = load_font("demi", max(22, int(30 * node_h / 96)))
    for index, node in enumerate(nodes):
        ny = area_top + index * gap + (gap - node_h) / 2
        x0, x1 = cx - node_w / 2, cx + node_w / 2
        fill = (15, 30, 54) if index else (24, 40, 66)
        outline = _blend(CYAN, NAVY, 0.85 if index == 0 else 0.55)
        draw.rounded_rectangle((x0, ny, x1, ny + node_h), radius=int(24 * unit), fill=fill, outline=outline, width=2)
        dot_r = node_h * 0.14
        dot_x = x0 + 30 * unit
        dot_y = ny + node_h / 2
        draw.ellipse((dot_x - dot_r, dot_y - dot_r, dot_x + dot_r, dot_y + dot_r), fill=YELLOW if index == 0 else CYAN)
        text_x = dot_x + dot_r + 18 * unit
        max_w = x1 - text_x - 20 * unit
        label = node.upper()
        while len(label) > 2 and draw.textlength(label, font=node_font) > max_w:
            label = label[:-2].rstrip()
        draw.text((text_x, ny + node_h / 2), label, font=node_font, fill=TEXT, anchor="lm")
        if index < count - 1:
            arrow_top = ny + node_h
            arrow_bottom = ny + gap
            tip = 12 * unit
            draw.line((cx, arrow_top, cx, arrow_bottom - tip), fill=_blend(CYAN, NAVY, 0.65), width=max(2, int(3 * unit)))
            draw.polygon([(cx - 9 * unit, arrow_bottom - tip - 2), (cx + 9 * unit, arrow_bottom - tip - 2), (cx, arrow_bottom)], fill=CYAN)

    draw.text((mx, bottom - 36), "Original Silicon Sutra diagram", font=load_font("mono", 19), fill=DIM)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path, quality=94)
    return path


def make_scene_graphic(scene: dict[str, Any], path: Path, width: int = 1080, height: int = 1920, kind: str = "illustration") -> Path:
    if kind == "chart":
        return make_chart_graphic(scene, path, width, height)
    if kind == "map":
        return make_map_graphic(scene, path, width, height)
    if kind in {"motion_graphic", "split_screen"}:
        return make_diagram_graphic(scene, path, width, height)
    return make_fallback_graphic(scene, path, width, height)


# --- Intro / outro frame generation ------------------------------------------


def _ease_out(t: float) -> float:
    return 1 - (1 - clamp(t, 0, 1)) ** 3


def _ease_in_out(t: float) -> float:
    t = clamp(t, 0, 1)
    return t * t * (3 - 2 * t)


def make_intro_frames(
    folder: Path,
    topic: str,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float = 2.6,
    channel: str = "Silicon Sutra",
) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    count = max(2, int(duration * fps))
    base = base_canvas(width, height, seed=7)
    frames: list[Path] = []
    for frame in range(count):
        t = frame / max(1, count - 1)
        image = base.copy()
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        cx, cy = width // 2, int(height * 0.42)
        # Expanding rings.
        for index in range(3):
            phase = (t * 1.4 + index / 3) % 1.0
            radius = int(60 + phase * 420)
            alpha = int(150 * (1 - phase))
            draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(*CYAN, alpha), width=2)
        # Sweeping scan line.
        scan_y = int(height * 0.18 + t * height * 0.64)
        draw.line((0, scan_y, width, scan_y), fill=(*CYAN, 26), width=2)
        # Orb.
        orb_r = int(34 + 8 * math.sin(t * math.tau * 2))
        draw.ellipse((cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r), fill=YELLOW)
        draw.ellipse((cx - orb_r * 2, cy - orb_r * 2, cx + orb_r * 2, cy + orb_r * 2), outline=(*CYAN, 80), width=2)
        # Brand.
        _brand(draw, 56, 54, 32)
        # Topic title.
        title = topic.strip()[:90]
        title_font = load_font("heavy", 68)
        lines = wrap(draw, title, title_font, width - 140)[:4]
        y = int(height * 0.56)
        reveal = _ease_out(t * 1.8)
        for index, line in enumerate(lines):
            alpha = int(255 * clamp(reveal - index * 0.12, 0, 1))
            draw.text((60, y), line, font=title_font, fill=(*TEXT, alpha))
            y += 78
        draw.rounded_rectangle((60, y + 26, 60 + int(180 * reveal), y + 34), radius=4, fill=(*YELLOW, 255))
        draw.text((60, y + 64), "TECH INTELLIGENCE · DAILY BRIEF", font=load_font("mono", 22), fill=(*CYAN, int(220 * reveal)))
        # Channel / date bottom.
        draw.text((60, height - 190), channel.upper(), font=load_font("heavy", 30), fill=TEXT)
        draw.text((60, height - 146), "SIGNAL OVER NOISE", font=load_font("mono", 20), fill=DIM)
        # Fade in/out.
        fade = min(1.0, t * 6, (1 - t) * 6)
        layer.putalpha(layer.getchannel("A").point(lambda p: int(p * clamp(fade, 0, 1))))
        image = Image.alpha_composite(image, layer)
        out = folder / f"f{frame:04d}.png"
        image.convert("RGB").save(out, quality=92)
        frames.append(out)
    return frames


def make_outro_frames(
    folder: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float = 3.0,
    channel: str = "Silicon Sutra",
) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    count = max(2, int(duration * fps))
    base = base_canvas(width, height, seed=19)
    frames: list[Path] = []
    for frame in range(count):
        t = frame / max(1, count - 1)
        image = base.copy()
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        _brand(draw, 56, 54, 32)
        reveal = _ease_out(t * 2.0)
        title = "That's the signal."
        font = load_font("heavy", 82)
        lines = wrap(draw, title, font, width - 140)
        y = int(height * 0.38)
        for line in lines:
            draw.text((60, y), line, font=font, fill=(*TEXT, int(255 * reveal)))
            y += 92
        draw.text(
            (60, y + 40),
            "Follow Silicon Sutra for daily tech intelligence.",
            font=load_font("medium", 34),
            fill=(*MUTED, int(255 * reveal)),
        )
        draw.rounded_rectangle((60, y + 120, 60 + int(220 * reveal), y + 128), radius=4, fill=(*YELLOW, 255))
        # Subscribe pill.
        draw.rounded_rectangle((60, height - 360, 420, height - 280), radius=40, fill=(*CYAN, int(230 * reveal)))
        draw.text((100, height - 342), "FOLLOW THE SIGNAL", font=load_font("mono", 22), fill=NAVY)
        draw.text((60, height - 190), channel.upper(), font=load_font("heavy", 30), fill=TEXT)
        fade = min(1.0, t * 5, (1 - t) * 5)
        layer.putalpha(layer.getchannel("A").point(lambda p: int(p * clamp(fade, 0, 1))))
        image = Image.alpha_composite(image, layer)
        out = folder / f"f{frame:04d}.png"
        image.convert("RGB").save(out, quality=92)
        frames.append(out)
    return frames
