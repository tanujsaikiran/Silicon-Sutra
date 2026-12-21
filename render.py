"""Turn a script's scenes into crisp editorial MP4s using the personal voice, stock footage, Pillow, and FFmpeg."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

import audio_bed
import voice as voice_module
from config import (
    CACHE,
    CHANNEL_NAME,
    FOOTAGE_DIR,
    FONT_PATH,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MUSIC_BED,
    PEXELS_API_KEY,
    PIXABAY_API_KEY,
    RENDER_CRF,
    RENDER_FPS,
    RENDER_PRESET,
    STOCK_SOURCES,
    TARGET_LUFS,
    TRANSITION,
)

# --- Typography ----------------------------------------------------------------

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
        ("/Library/Fonts/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf", 0),
    ],
    "demi": [
        ("/System/Library/Fonts/Avenir Next.ttc", 2),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 10),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf", 0),
    ],
    "medium": [
        ("/System/Library/Fonts/Avenir Next.ttc", 5),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 0),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
        ("C:/Windows/Fonts/arial.ttf", 0),
    ],
    "mono_bold": [
        ("/System/Library/Fonts/Menlo.ttc", 1),
        ("/System/Library/Fonts/SFNSMono.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 0),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("C:/Windows/Fonts/consolab.ttf", 0),
    ],
    "mono": [
        ("/System/Library/Fonts/Menlo.ttc", 0),
        ("/System/Library/Fonts/SFNSMono.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
        ("C:/Windows/Fonts/consola.ttf", 0),
    ],
}

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def get_font_path(bold: bool = True) -> str | None:
    if FONT_PATH and Path(FONT_PATH).is_file():
        return FONT_PATH
    key = "bold" if bold else "medium"
    for candidate, _ in _FONT_SPECS[key]:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _load_font(style: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cache_key = (style, size)
    cached = _FONT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None
    if FONT_PATH and Path(FONT_PATH).is_file() and style in {"heavy", "bold", "demi", "medium"}:
        font = ImageFont.truetype(FONT_PATH, size)
    else:
        for path, index in _FONT_SPECS.get(style, _FONT_SPECS["bold"]):
            if path and Path(path).is_file():
                try:
                    font = ImageFont.truetype(path, size, index=index)
                    break
                except OSError:
                    continue
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[cache_key] = font
    return font


def get_font(size: int) -> ImageFont.ImageFont:
    return _load_font("bold", size)


# --- Theme Palette -------------------------------------------------------------

ACCENT_YELLOW = (255, 212, 38, 255)  # #FFD426 — crisp editorial yellow

THEMES = {
    "dark": {
        "name": "dark",
        "bg": (9, 11, 16, 255),
        "bg_rgb": (9, 11, 16),
        "grid": (255, 255, 255, 13),
        "reg_mark": (255, 255, 255, 42),
        "divider": (255, 255, 255, 34),
        "ink": (248, 250, 252, 255),
        "muted": (158, 168, 184, 255),
        "subtle": (118, 128, 144, 255),
        "card": (18, 22, 31, 255),
        "card_border": (255, 255, 255, 34),
        "watermark": (255, 255, 255, 10),
        "shadow": (0, 0, 0, 155),
        "caption_base": (248, 250, 252, 255),
        "caption_active_text": (12, 14, 18, 255),
        "caption_active_bg": ACCENT_YELLOW,
        "caption_shadow": (0, 0, 0, 200),
        "pill_bg": (10, 12, 16, 232),
        "pill_text": (248, 250, 252, 255),
        "counter_dim": (130, 138, 152, 255),
        "barcode": (255, 255, 255, 110),
    },
    "light": {
        "name": "light",
        "bg": (245, 246, 242, 255),
        "bg_rgb": (245, 246, 242),
        "grid": (17, 24, 39, 13),
        "reg_mark": (17, 24, 39, 44),
        "divider": (17, 24, 39, 32),
        "ink": (13, 17, 23, 255),
        "muted": (78, 88, 102, 255),
        "subtle": (110, 120, 134, 255),
        "card": (255, 255, 255, 255),
        "card_border": (17, 24, 39, 26),
        "watermark": (17, 24, 39, 10),
        "shadow": (17, 24, 39, 48),
        "caption_base": (13, 17, 23, 255),
        "caption_active_text": (13, 17, 23, 255),
        "caption_active_bg": ACCENT_YELLOW,
        "caption_shadow": (255, 255, 255, 0),
        "pill_bg": (13, 17, 23, 235),
        "pill_text": (248, 250, 252, 255),
        "counter_dim": (118, 126, 138, 255),
        "barcode": (17, 24, 39, 115),
    },
}


def theme_for_scene(index: int, portrait: bool) -> dict[str, Any]:
    """Alternate dark obsidian and studio paper light frames like the reference template."""
    if portrait:
        return THEMES["dark"] if index % 2 == 0 else THEMES["light"]
    # For long-form horizontal, switch themes every 2 scenes for calm documentary rhythm.
    return THEMES["dark"] if (index // 2) % 2 == 0 else THEMES["light"]


# --- Subprocess helpers --------------------------------------------------------

def run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"Command failed: {' '.join(command[:3])}...\n{result.stderr[-1500:]}"
        )
    return result.stdout


def duration(path: Path) -> float:
    output = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ]
    )
    try:
        return float(output.strip())
    except ValueError as exc:
        raise RuntimeError(f"Could not read media duration for {path}") from exc


def video_size(path: Path) -> tuple[int, int]:
    output = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(path),
        ]
    )
    try:
        width, height = output.strip().split(",")[:2]
        return int(width), int(height)
    except (ValueError, IndexError) as exc:
        raise RuntimeError(f"Could not read video dimensions for {path}") from exc


def _is_valid_clip(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 40_000:
        return False
    try:
        w, h = video_size(path)
        dur = duration(path)
        return w >= 480 and h >= 360 and dur >= 2.0
    except Exception:
        return False


# --- Stock Footage Search & Relevance Scoring ----------------------------------

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "close", "closeup", "for",
    "from", "in", "into", "is", "it", "of", "on", "or", "shot", "the", "to",
    "up", "view", "with", "background", "video", "hd", "4k", "footage",
}

_JUNK_TAGS = {
    "cartoon", "animation", "animated", "3d render", "3d", "illustration",
    "drawing", "anime", "sketch", "cgi", "render", "emoji", "meme",
    "strawberry", "fruit", "vegetable", "flower", "cat", "dog", "kitten",
    "puppy", "wedding", "birthday", "santa", "christmas", "easter",
    "alien", "ufo", "dragon", "unicorn", "zombie", "monster", "planet",
    "nebula", "galaxy", "outer space", "noise", "static", "tv static",
    "glitch", "vhs", "confetti", "fireworks", "quarantine", "biohazard",
    "covid", "coronavirus", "vaccine", "wine", "champagne", "beer",
    "guitar", "violin", "trumpet", "saxophone", "green screen", "chroma",
    "subscribe", "intro", "outro", "logo reveal", "lower third", "template",
    "monkey", "primate", "langur", "ape", "wildlife", "animal", "zoo",
    "castle", "cathedral", "chairlift", "ski lift", "skiing", "snow",
    "crescent moon", "moonlight", "candle", "candlelight", "egg", "yolk",
    "breakfast", "bread", "bun", "gas stove", "picnic", "smokestack",
    "coal", "pollution", "climate change", "beach", "seaside", "reservoir",
    "waterfall", "spillway", "cable-stayed", "suspension bridge",
}

_GENERIC_SINGLE_WORDS = {
    "person", "people", "man", "woman", "hand", "hands", "finger", "fingers",
    "empty", "warm", "modern", "dark", "light", "bright", "digital", "cable",
    "view", "scene", "morning", "night", "living", "room", "counter", "desk",
    "screen", "power", "trip", "old", "new", "big", "small", "cute",
}

_TECH_FALLBACKS: list[str] = []


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) >= 3 and t not in _STOPWORDS}


def _score_pixabay_hit(
    hit: dict[str, Any],
    query: str,
    portrait: bool,
    context_text: str = "",
) -> float:
    """Rank Pixabay hits strictly by real-footage quality, primary-tag match, and narration fit."""
    hit_type = str(hit.get("type") or "").lower()
    if hit_type == "animation":
        return -1000.0
    if hit.get("isLowQuality"):
        return -500.0
    if hit.get("isAiGenerated"):
        return -160.0

    dur = float(hit.get("duration") or 0)
    if dur < 3.5:
        return -200.0

    tags_raw = str(hit.get("tags") or "").lower()
    tag_list = [part.strip() for part in tags_raw.split(",") if part.strip()]
    primary_raw = ", ".join(tag_list[:5])
    primary_tokens = _tokenize(primary_raw)
    tag_tokens = _tokenize(tags_raw)
    query_tokens = _tokenize(query)
    context_tokens = _tokenize(context_text)
    allowed_text = f"{query} {context_text}".lower()

    score = 0.0
    if hit_type == "film":
        score += 30.0

    # Strict relevance: primary (first 5) tags describe what is ACTUALLY on screen.
    if query_tokens:
        primary_hits = len(primary_tokens & query_tokens)
        exact_hits = len(tag_tokens & query_tokens)
        score += primary_hits * 36.0
        score += max(0, exact_hits - primary_hits) * 14.0
        if exact_hits == 0:
            score -= 120.0
        elif len(query_tokens) >= 2 and exact_hits == 1 and primary_hits == 0:
            score -= 70.0
        elif exact_hits == len(query_tokens):
            score += 28.0
        elif len(query_tokens) >= 3 and exact_hits == 1:
            # One single matching word out of 3 (e.g. "cable" matching "cable-stayed bridge").
            score -= 110.0

    # Reward extra overlap with the actual narration/headline topic.
    if context_tokens:
        ctx_primary = len(primary_tokens & context_tokens)
        score += min(30.0, ctx_primary * 12.0)

    # Heavily penalize off-topic spam tags unless the narration actually mentions them.
    for junk in _JUNK_TAGS:
        if junk in tags_raw and junk not in allowed_text:
            penalty = 120.0 if junk in primary_raw else 55.0
            score -= penalty

    if 6 <= dur <= 35:
        score += 8.0

    videos = hit.get("videos") or {}
    file_info = _pick_pixabay_file(videos)
    if not file_info:
        return -500.0
    vw = int(file_info.get("width") or 0)
    vh = int(file_info.get("height") or 0)
    if vw >= 1280 or vh >= 1280:
        score += 10.0
    elif vw >= 960 or vh >= 960:
        score += 5.0

    if vw and vh:
        ratio = vw / vh
        if portrait and ratio < 1.0:
            score += 10.0
        elif not portrait and ratio >= 1.4:
            score += 10.0
        elif 1.2 <= ratio <= 1.9:
            score += 8.0

    downloads = max(1, int(hit.get("downloads") or 1))
    likes = max(0, int(hit.get("likes") or 0))
    score += min(12.0, math.log10(downloads) * 2.4 + math.log10(likes + 1) * 1.2)
    return score


def _pick_pixabay_file(videos: dict[str, Any]) -> dict[str, Any] | None:
    """Choose crisp HD (1080p-ish) instead of bloated 4K for fast, sharp rendering."""
    candidates = []
    for tier in ("small", "medium", "large", "tiny"):
        info = videos.get(tier)
        if not isinstance(info, dict) or not info.get("url"):
            continue
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        if max(w, h) < 720:
            continue
        # Target ~1280–1920px wide (sharp inside viewport, small & fast to decode).
        dist = abs(max(w, h) - 1600)
        candidates.append((dist, info))
    if not candidates:
        for tier in ("medium", "small", "large", "tiny"):
            info = videos.get(tier)
            if isinstance(info, dict) and info.get("url"):
                return info
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _cached_json(key: str, fetch: Callable[[], Any]) -> Any:
    """Cache stock-footage search results for 24 hours."""
    cache_path = CACHE / f"search_{hashlib.md5(key.encode()).hexdigest()}.json"
    if cache_path.exists() and time.time() - cache_path.stat().st_mtime < 86400:
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"  | ignoring invalid search cache {cache_path.name}: {exc}")

    data = fetch()
    cache_path.write_text(json.dumps(data), encoding="utf-8")
    return data


def _download(url: str, destination: Path) -> Path:
    if destination.exists() and destination.stat().st_size > 40_000:
        return destination
    response = requests.get(url, timeout=180)
    response.raise_for_status()
    tmp = destination.with_suffix(".part")
    tmp.write_bytes(response.content)
    tmp.replace(destination)
    return destination


def _build_query_chain(keyword: str, scene: dict[str, Any] | None = None) -> list[str]:
    queries: list[str] = []
    raw_items: list[str] = [keyword]
    if scene:
        alts = scene.get("alt_keywords")
        if isinstance(alts, list):
            raw_items.extend(str(a) for a in alts if isinstance(a, str) and a.strip())
    for item in raw_items:
        clean = re.sub(r"[^a-zA-Z0-9\s-]", " ", item or "").strip()
        clean = re.sub(r"\s+", " ", clean)
        if not clean:
            continue
        queries.append(clean)
        words = [
            w for w in clean.split()
            if len(w) >= 3 and w.lower() not in _STOPWORDS and w.lower() not in _GENERIC_SINGLE_WORDS
        ]
        if len(words) >= 2:
            queries.append(" ".join(words[:2]))
            queries.append(" ".join(words[-2:]))
        elif len(words) == 1:
            queries.append(words[0])
    deduped: list[str] = []
    seen: set[str] = set()
    for q in queries:
        ql = q.lower()
        if ql and ql not in seen:
            seen.add(ql)
            deduped.append(q)
    return deduped


def _select_clip_with_gemini(
    scene: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> int | None:
    """Use Gemini as a fast semantic editor to pick ONLY a genuinely relevant clip ID (or null)."""
    if not GEMINI_API_KEY or not candidates:
        return None
    headline = str(scene.get("headline") or "").strip()
    narration = str(scene.get("narration") or "").strip()
    context = str(scene.get("context") or "").strip()
    compact = [
        {
            "id": h.get("id"),
            "tags": str(h.get("tags") or "")[:120],
            "duration": h.get("duration"),
        }
        for h in candidates[:12]
    ]
    key_payload = json.dumps({"h": headline, "n": narration, "c": compact}, sort_keys=True)
    cache_dir = CACHE / "clip_picks"
    cache_dir.mkdir(exist_ok=True)
    cache_file = cache_dir / f"{hashlib.md5(key_payload.encode()).hexdigest()}.json"
    if cache_file.exists():
        try:
            saved = json.loads(cache_file.read_text(encoding="utf-8"))
            return saved.get("clip_id")
        except (OSError, json.JSONDecodeError):
            pass

    prompt = (
        "You are a strict video editor matching B-roll stock clips to a tech news narration.\n"
        f"Headline: {headline}\n"
        f"Context: {context}\n"
        f"Narration: {narration}\n\n"
        "Candidate stock video clips (each shows real footage described by its tags):\n"
        f"{json.dumps(compact, ensure_ascii=False)}\n\n"
        "Pick the ONE clip id that clearly and naturally illustrates what the narration is explaining. "
        "Be STRICT: reject anything unrelated or misleading (animals, monkeys, bridges for charging cables, "
        "coal power plants for portable lithium batteries, random beaches/castles/food/moon windows, "
        "generic unrelated scenery). If NONE clearly match, return null.\n"
        'Return ONLY JSON: {"clip_id": <int or null>, "reason": "<short reason>"}'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    try:
        resp = requests.post(
            url,
            headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                },
            },
            timeout=20,
        )
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        picked = parsed.get("clip_id")
        valid_ids = {h.get("id") for h in candidates}
        result_id = picked if picked in valid_ids else None
        cache_file.write_text(json.dumps({"clip_id": result_id, "reason": parsed.get("reason", "")}), encoding="utf-8")
        return result_id
    except Exception:
        return None


def _pixabay(
    keyword: str,
    portrait: bool,
    used: set[str],
    scene: dict[str, Any] | None = None,
) -> Path | None:
    if not PIXABAY_API_KEY:
        return None
    context_text = (
        f"{scene.get('headline', '')} {scene.get('context', '')} {scene.get('narration', '')}"
        if scene
        else ""
    )
    queries = _build_query_chain(keyword, scene)
    candidates_by_id: dict[int, dict[str, Any]] = {}
    scored_pool: list[tuple[float, dict[str, Any], str]] = []

    for query in queries[:4]:
        try:
            data = _cached_json(
                f"pixabay:film:v2:{query}",
                lambda q=query: _fetch_pixabay(q),
            )
        except (requests.RequestException, ValueError, OSError) as exc:
            print(f"  | Pixabay search failed ({query}): {exc}")
            continue
        hits = list(data.get("hits", []))
        for hit in hits:
            hid = hit.get("id")
            if hid is None or f"pb{hid}" in used:
                continue
            score = _score_pixabay_hit(hit, query, portrait, context_text=context_text)
            if score < 30.0:
                continue
            prev = candidates_by_id.get(hid)
            if prev is None or score > prev.get("_score", -999):
                hit_copy = dict(hit)
                hit_copy["_score"] = score
                hit_copy["_query"] = query
                candidates_by_id[hid] = hit_copy

    if not candidates_by_id:
        return None

    ranked = sorted(candidates_by_id.values(), key=lambda h: h["_score"], reverse=True)
    # Ask Gemini to strictly verify the best visual match against the actual narration!
    chosen_order: list[dict[str, Any]] = []
    if scene and GEMINI_API_KEY:
        picked_id = _select_clip_with_gemini(scene, ranked[:12])
        if picked_id is not None:
            for h in ranked:
                if h.get("id") == picked_id:
                    chosen_order.append(h)
                    break
        else:
            # Gemini rejected all candidates as unrelated -> return None so we show a crisp editorial info card!
            print(f"  | no truly relevant stock clip for {keyword!r}; using editorial card")
            return None
    else:
        # Offline / no-key mode: require a very high strict score.
        chosen_order = [h for h in ranked[:6] if h["_score"] >= 85.0]

    for hit in chosen_order:
        clip_id = f"pb{hit.get('id')}"
        if clip_id in used:
            continue
        file_info = _pick_pixabay_file(hit.get("videos", {}))
        url = file_info.get("url") if file_info else None
        if not url:
            continue
        dest = CACHE / f"{clip_id}.mp4"
        try:
            clip = _download(url, dest)
        except requests.RequestException as exc:
            print(f"  | Pixabay download failed: {exc}")
            continue
        if not _is_valid_clip(clip):
            clip.unlink(missing_ok=True)
            continue
        used.add(clip_id)
        tags = str(hit.get("tags") or "")[:65]
        print(f"  | clip [{hit.get('_query')}] score={hit.get('_score', 0):.0f} {clip_id}: {tags}")
        return clip
    return None


def _fetch_pixabay(query: str) -> dict:
    response = requests.get(
        "https://pixabay.com/api/videos/",
        params={
            "key": PIXABAY_API_KEY,
            "q": query[:100],
            "video_type": "film",
            "per_page": 30,
            "safesearch": "true",
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def _pexels(
    keyword: str,
    portrait: bool,
    used: set[str],
    scene: dict[str, Any] | None = None,
) -> Path | None:
    if not PEXELS_API_KEY:
        return None
    target_width = 1080 if portrait else 1600
    for query in _build_query_chain(keyword, scene)[:3]:
        try:
            data = _cached_json(
                f"pexels:v2:{query}:{portrait}",
                lambda q=query: _fetch_pexels(q, portrait),
            )
        except (requests.RequestException, ValueError, OSError) as exc:
            print(f"  | Pexels search failed ({query}): {exc}")
            continue
        videos = list(data.get("videos", []))
        for video in videos:
            video_id = video.get("id")
            clip_id = f"px{video_id}"
            if video_id is None or clip_id in used:
                continue
            if float(video.get("duration") or 0) < 3.5:
                continue
            files = [
                file
                for file in video.get("video_files", [])
                if file.get("file_type") == "video/mp4"
                and (file.get("width") or 0) >= 720
                and file.get("link")
            ]
            if not files:
                continue
            files.sort(key=lambda file: abs(file["width"] - target_width))
            dest = CACHE / f"{clip_id}.mp4"
            try:
                clip = _download(files[0]["link"], dest)
            except requests.RequestException as exc:
                print(f"  | Pexels download failed: {exc}")
                continue
            if not _is_valid_clip(clip):
                clip.unlink(missing_ok=True)
                continue
            used.add(clip_id)
            return clip
    return None


def _fetch_pexels(query: str, portrait: bool) -> dict:
    response = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": PEXELS_API_KEY},
        params={
            "query": query,
            "orientation": "portrait" if portrait else "landscape",
            "per_page": 20,
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def _local(
    keyword: str,
    portrait: bool,
    used: set[str],
    scene: dict[str, Any] | None = None,
) -> Path | None:
    clips = [
        path
        for path in FOOTAGE_DIR.glob("*")
        if path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}
    ]
    random.shuffle(clips)
    words = [word.lower() for word in keyword.split()]
    clips.sort(key=lambda path: not any(word in path.stem.lower() for word in words))
    for path in clips:
        identity = str(path.resolve())
        if identity not in used:
            used.add(identity)
            return path
    return None


def find_clip(
    keyword: str,
    portrait: bool,
    used: set[str],
    scene: dict[str, Any] | None = None,
) -> Path | None:
    sources = {
        "pixabay": _pixabay,
        "pexels": _pexels,
        "local": _local,
    }
    for name in STOCK_SOURCES:
        source = sources.get(name)
        if source is None:
            print(f"  | ignoring unknown stock source: {name}")
            continue
        clip = source(keyword, portrait, used, scene)
        if clip:
            return clip
    return None


# --- Drawing Helpers -----------------------------------------------------------

def wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _pick_highlight(scene: dict[str, Any], headline: str) -> str | None:
    words = [w for w in headline.split() if len(re.sub(r"[^a-zA-Z0-9]", "", w)) >= 3]
    if not words:
        return None
    keyword = str(scene.get("keyword") or "").lower()
    if keyword:
        best: tuple[int, str] | None = None
        for kw in _tokenize(keyword):
            for word in words:
                clean = re.sub(r"[^a-z0-9]", "", word.lower())
                if kw in clean or (len(kw) >= 4 and kw[:4] in clean):
                    score = len(clean)
                    if best is None or score > best[0]:
                        best = (score, word)
        if best:
            return best[1]
    # Fallback: highlight the final strong word (gives the clean reference accent look).
    skip = {"the", "and", "for", "with", "that", "this", "from", "into", "over", "your", "are", "was"}
    strong = [w for w in words if re.sub(r"[^a-z]", "", w.lower()) not in skip]
    return strong[-1] if strong else words[-1]


def _pick_watermark(scene: dict[str, Any], headline: str) -> str:
    highlight = _pick_highlight(scene, headline)
    if highlight:
        clean = re.sub(r"[^a-zA-Z0-9]", "", highlight).upper()
        if len(clean) >= 3:
            return clean
    chapter = str(scene.get("chapter") or "TECH").strip().upper()
    return chapter.split()[0]


def _draw_grid_background(
    width: int,
    height: int,
    theme: dict[str, Any],
    portrait: bool,
) -> Image.Image:
    """Render the crisp editorial architectural grid with corner brackets and marks."""
    img = Image.new("RGBA", (width, height), theme["bg"])
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    step = 80 if portrait else 96
    grid_color = theme["grid"]
    for x in range(0, width, step):
        draw.line((x, 0, x, height), fill=grid_color, width=1)
    for y in range(0, height, step):
        draw.line((0, y, width, y), fill=grid_color, width=1)

    # Subtle registration marks (+ and tiny triangles) on grid intersections.
    mark_color = theme["reg_mark"]
    cross_pts = (
        [(80, 560), (width - 80, 560), (80, 1280), (width - 80, 1280)]
        if portrait
        else [(96, 384), (width - 96, 384), (96, 768), (width - 96, 768)]
    )
    for cx, cy in cross_pts:
        draw.line((cx - 7, cy, cx + 7, cy), fill=mark_color, width=2)
        draw.line((cx, cy - 7, cx, cy + 7), fill=mark_color, width=2)

    tri_y = int(height * 0.72) if portrait else int(height * 0.80)
    for tx in (int(width * 0.12), int(width * 0.88)):
        draw.polygon([(tx, tri_y - 7), (tx - 7, tri_y + 6), (tx + 7, tri_y + 6)], outline=mark_color)

    # Corner viewfinder crop brackets.
    bx = 34 if portrait else 40
    by_top = 42 if portrait else 28
    by_bot = height - (44 if portrait else 28)
    blen = 28
    for (x0, y0, dx, dy) in (
        (bx, by_top, blen, blen),
        (width - bx, by_top, -blen, blen),
        (bx, by_bot, blen, -blen),
        (width - bx, by_bot, -blen, -blen),
    ):
        draw.line((x0, y0, x0 + dx, y0), fill=mark_color, width=2)
        draw.line((x0, y0, x0, y0 + dy), fill=mark_color, width=2)

    return Image.alpha_composite(img, layer)


def _draw_barcode(
    draw: ImageDraw.ImageDraw,
    x_right: int,
    y: int,
    height: int,
    color: tuple[int, int, int, int],
    seed: int = 1,
) -> None:
    rng = random.Random(seed)
    widths = [2, 1, 3, 1, 2, 2, 1, 3, 1, 1, 2, 3, 1, 2, 1, 2, 3, 1, 2, 1]
    total_w = sum(w + 2 for w in widths)
    cursor = x_right - total_w
    for idx, w in enumerate(widths):
        bar_h = height if idx % 3 != 0 else height - 3
        if rng.random() > 0.08:
            draw.rectangle((cursor, y, cursor + w - 1, y + bar_h), fill=color)
        cursor += w + 2


def _draw_brand_wordmark(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    theme: dict[str, Any],
) -> None:
    name = CHANNEL_NAME.strip() or "Tech Byte"
    parts = name.split()
    heavy = _load_font("heavy", size)
    medium = _load_font("medium", size)
    if len(parts) >= 2:
        first = parts[0].upper()
        rest = " ".join(parts[1:])
        draw.text((x, y), first, font=heavy, fill=theme["ink"])
        cx = x + int(draw.textlength(first, font=heavy)) + 12
        # Crisp yellow square bullet aligned to cap height midline.
        dot_s = max(8, int(size * 0.26))
        bbox = draw.textbbox((x, y), first, font=heavy)
        cap_mid = (bbox[1] + bbox[3]) // 2
        dot_y = cap_mid - dot_s // 2
        draw.rounded_rectangle((cx, dot_y, cx + dot_s, dot_y + dot_s), radius=3, fill=ACCENT_YELLOW)
        draw.text((cx + dot_s + 12, y), rest, font=medium, fill=theme["muted"])
    else:
        draw.text((x, y), name.upper(), font=heavy, fill=theme["ink"])


def _draw_headline_with_highlight(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.ImageFont,
    font_size: int,
    x_center: int | None,
    x_left: int | None,
    y: int,
    line_height: int,
    highlight: str | None,
    theme: dict[str, Any],
) -> None:
    hl_clean = re.sub(r"[^a-z0-9]", "", highlight.lower()) if highlight else ""
    space_w = draw.textlength(" ", font=font)
    is_dark = theme["name"] == "dark"
    for line in lines:
        line_w = draw.textlength(line, font=font)
        line_x = int(x_center - line_w / 2) if x_center is not None else int(x_left or 0)
        cursor = line_x
        for word in line.split():
            w_len = draw.textlength(word, font=font)
            clean = re.sub(r"[^a-z0-9]", "", word.lower())
            if hl_clean and clean == hl_clean:
                if is_dark:
                    # Crisp electric yellow underline bar strictly below baseline (high contrast with white text).
                    bbox = draw.textbbox((cursor, y), word, font=font)
                    bar_y0 = bbox[3] + 6
                    bar_y1 = bar_y0 + max(8, int(font_size * 0.14))
                    draw.rounded_rectangle(
                        (cursor - 4, bar_y0, cursor + w_len + 4, bar_y1),
                        radius=5,
                        fill=ACCENT_YELLOW,
                    )
                else:
                    # Warm magazine highlighter sweep behind lower half (high contrast with dark ink).
                    bar_y0 = y + int(font_size * 0.66)
                    bar_y1 = y + int(font_size * 1.12)
                    draw.rounded_rectangle(
                        (cursor - 8, bar_y0, cursor + w_len + 8, bar_y1),
                        radius=7,
                        fill=ACCENT_YELLOW,
                    )
            draw.text((cursor, y), word, font=font, fill=theme["ink"])
            cursor += w_len + space_w
        y += line_height


def _media_viewport(
    width: int,
    height: int,
    portrait: bool,
    clip_size: tuple[int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Compute exact unobstructed rounded viewport box (x, y, vw, vh) for stock footage."""
    if portrait:
        if clip_size and clip_size[0] < clip_size[1]:
            # True portrait clip: balanced vertical centerpiece viewport.
            vw, vh = 680, 720
            vx = (width - vw) // 2
            vy = 485
            return vx, vy, vw, vh
        # Landscape clip (most Pixabay film clips): crisp wide 16:10/16:9 viewport, ZERO face slicing!
        vw = 948
        vh = 560
        vx = (width - vw) // 2
        vy = 525
        return vx, vy, vw, vh
    # Long-form 1920x1080: generous right-side 16:9 stage.
    vw = 992
    vh = 558
    vx = 844
    vy = 186
    return vx, vy, vw, vh


def _rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    return mask


def _draw_source_badge(
    draw: ImageDraw.ImageDraw,
    x: int,
    y_bottom: int,
    text: str,
    theme: dict[str, Any],
    size: int = 21,
) -> None:
    font = _load_font("bold", size)
    label = text.strip()[:34]
    tw = draw.textlength(label, font=font)
    pw = int(tw + 32)
    ph = size + 18
    y0 = y_bottom - ph
    draw.rounded_rectangle(
        (x, y0, x + pw, y_bottom),
        radius=ph // 2,
        fill=theme["pill_bg"],
    )
    draw.text((x + 16, y0 + 7), label, font=font, fill=theme["pill_text"])


def _draw_scene_canvas(
    video_title: str,
    scene: dict[str, Any],
    width: int,
    height: int,
    portrait: bool,
    index: int = 0,
    total: int = 0,
    viewport: tuple[int, int, int, int] | None = None,
    cutout_viewport: bool = False,
) -> Image.Image:
    """Build the complete editorial template layer.

    When cutout_viewport=True, the rounded viewport interior is punched out to alpha=0
    so crisp HD moving footage shows through cleanly behind the offset yellow frame.
    """
    theme = theme_for_scene(index, portrait)
    canvas = _draw_grid_background(width, height, theme, portrait)
    draw = ImageDraw.Draw(canvas, "RGBA")

    margin = 62 if portrait else 78
    fig_num = f"{index + 1:02d}"
    fig_total = f"{max(total, index + 1):02d}"
    chapter = str(scene.get("chapter") or "TECH BRIEF").strip().upper()
    headline = str(scene.get("headline") or video_title or "Tech Brief").strip()
    context = str(scene.get("context") or "").strip()
    source_name = str(scene.get("source_name") or "").strip()

    # --- Header ---
    header_y = 66 if portrait else 44
    _draw_brand_wordmark(draw, margin, header_y, 32 if portrait else 28, theme)
    sub_font = _load_font("mono_bold", 16 if portrait else 15)
    draw.text((margin, header_y + (42 if portrait else 36)), chapter[:30], font=sub_font, fill=theme["muted"])

    fig_font = _load_font("mono_bold", 18 if portrait else 16)
    circle_r = 21 if portrait else 19
    cx = width - margin - circle_r
    cy = header_y + (26 if portrait else 22)
    draw.ellipse((cx - circle_r, cy - circle_r, cx + circle_r, cy + circle_r), outline=theme["ink"], width=2)
    num_w = draw.textlength(fig_num, font=fig_font)
    draw.text((cx - num_w / 2, cy - (11 if portrait else 10)), fig_num, font=fig_font, fill=theme["ink"])
    fig_label = f"FIG. {fig_num}"
    fl_w = draw.textlength(fig_label, font=fig_font)
    draw.text((cx - circle_r - 14 - fl_w, cy - (11 if portrait else 10)), fig_label, font=fig_font, fill=theme["muted"])

    div_y = header_y + (76 if portrait else 64)
    draw.line((margin, div_y, width - margin, div_y), fill=theme["divider"], width=2)

    vx, vy, vw, vh = viewport or _media_viewport(width, height, portrait)
    radius = 28 if portrait else 24

    if portrait:
        # --- Shorts top counter + crisp centered headline ---
        if total:
            counter_font = _load_font("heavy", 34)
            slash_part = f" / {fig_total}"
            sw = draw.textlength(slash_part, font=counter_font)
            nw = draw.textlength(fig_num, font=counter_font)
            tx = width - margin - sw - nw
            ty = div_y + 24
            num_box = draw.textbbox((tx, ty), fig_num, font=counter_font)
            draw.rounded_rectangle((tx - 4, num_box[3] + 5, tx + nw + 4, num_box[3] + 11), radius=3, fill=ACCENT_YELLOW)
            draw.text((tx, ty), fig_num, font=counter_font, fill=theme["ink"])
            draw.text((tx + nw, ty), slash_part, font=counter_font, fill=theme["counter_dim"])

        # Chapter indicator dot + kicker above headline
        kicker_font = _load_font("demi", 26)
        dot_y = div_y + 34
        draw.ellipse((margin, dot_y + 6, margin + 16, dot_y + 22), fill=ACCENT_YELLOW)
        draw.text((margin + 28, dot_y - 2), chapter[:28], font=kicker_font, fill=theme["muted"])

        # Centered bold display headline (max 2 lines)
        max_hw = width - margin * 2 - 20
        hl_size = 76
        hl_lines: list[str] = []
        hl_font = _load_font("heavy", hl_size)
        while hl_size >= 44:
            hl_font = _load_font("heavy", hl_size)
            cand = wrap(draw, headline, hl_font, max_hw)
            if len(cand) <= 2:
                hl_lines = cand
                break
            hl_size -= 4
        if not hl_lines:
            hl_font = _load_font("heavy", 44)
            hl_lines = wrap(draw, headline, hl_font, max_hw)[:2]
        hl_lh = int(hl_size * 1.12)
        hl_y = div_y + 92
        _draw_headline_with_highlight(
            draw,
            hl_lines,
            hl_font,
            hl_size,
            x_center=width // 2,
            x_left=None,
            y=hl_y,
            line_height=hl_lh,
            highlight=_pick_highlight(scene, headline),
            theme=theme,
        )

        # Short scannable context sub-line right below headline
        if context:
            ctx_font = _load_font("medium", 27)
            ctx_lines = wrap(draw, context, ctx_font, max_hw - 30)[:2]
            ctx_y = hl_y + hl_lh * len(hl_lines) + 28
            for i, line in enumerate(ctx_lines):
                lw = draw.textlength(line, font=ctx_font)
                draw.text(((width - lw) / 2, ctx_y + i * 35), line, font=ctx_font, fill=theme["muted"])

        # Adjust viewport slightly downward if headline + context needed extra vertical space
        actual_top_end = (
            hl_y + hl_lh * len(hl_lines) + (28 + 35 * min(2, len(wrap(draw, context, _load_font("medium", 27), max_hw - 30))) if context else 0)
        )
        vy = max(vy, actual_top_end + 36)
        vy = min(vy, 660)

        # --- Soft shadow + signature offset yellow plate behind viewport ---
        shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        sdraw.rounded_rectangle(
            (vx + 6, vy + 18, vx + vw + 18, vy + vh + 26),
            radius=radius,
            fill=theme["shadow"],
        )
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18))
        canvas = Image.alpha_composite(canvas, shadow_layer)
        draw = ImageDraw.Draw(canvas)

        # Offset yellow accent card peeking bottom-right (signature look from ref1!)
        draw.rounded_rectangle(
            (vx + 12, vy + 12, vx + vw + 12, vy + vh + 12),
            radius=radius,
            fill=ACCENT_YELLOW,
        )

        # Frame placeholder / cutout
        if cutout_viewport:
            mask = _rounded_mask(vw, vh, radius)
            # Punch transparent hole where the live video plays
            alpha_ch = canvas.getchannel("A")
            zero_patch = Image.new("L", (vw, vh), 0)
            inv_mask = mask.point(lambda p: 255 - p)
            current_patch = alpha_ch.crop((vx, vy, vx + vw, vy + vh))
            # Inside mask -> 0, outside mask -> keep
            from PIL import ImageChops
            punched = ImageChops.multiply(current_patch, inv_mask)
            alpha_ch.paste(punched, (vx, vy))
            canvas.putalpha(alpha_ch)
            draw = ImageDraw.Draw(canvas)
            draw.rounded_rectangle((vx, vy, vx + vw, vy + vh), radius=radius, outline=ACCENT_YELLOW, width=4)
        else:
            draw.rounded_rectangle(
                (vx, vy, vx + vw, vy + vh),
                radius=radius,
                fill=theme["card"],
                outline=ACCENT_YELLOW,
                width=4,
            )

        # Source pill inside bottom-left of viewport
        if source_name:
            _draw_source_badge(draw, vx + 22, vy + vh - 22, source_name, theme, size=21)

        # Callout metric card (only if source-backed) OR subtle key-point dot chip below viewport
        callout = scene.get("callout")
        pill_y = vy + vh + 44
        if isinstance(callout, dict) and callout.get("value") and callout.get("label"):
            val = str(callout["value"]).strip()[:22]
            lbl = str(callout["label"]).strip()[:60]
            vf = _load_font("heavy", 42)
            lf = _load_font("demi", 24)
            vw_txt = draw.textlength(val, font=vf)
            lw_txt = draw.textlength(lbl, font=lf)
            card_w = min(width - margin * 2, int(vw_txt + lw_txt + 104))
            card_h = 84
            cx0 = (width - card_w) // 2
            draw.rounded_rectangle(
                (cx0, pill_y, cx0 + card_w, pill_y + card_h),
                radius=42,
                fill=theme["card"],
                outline=theme["card_border"],
                width=2,
            )
            # Yellow value chip on left
            chip_w = int(vw_txt + 38)
            draw.rounded_rectangle(
                (cx0 + 10, pill_y + 10, cx0 + 10 + chip_w, pill_y + card_h - 10),
                radius=32,
                fill=ACCENT_YELLOW,
            )
            draw.text((cx0 + 29, pill_y + 15), val, font=vf, fill=(13, 17, 23, 255))
            draw.text((cx0 + 10 + chip_w + 18, pill_y + 27), lbl, font=lf, fill=theme["ink"])
        else:
            # Signature minimal yellow dot motif (from ref1)
            cy_dot = pill_y + 16
            draw.ellipse((width // 2 - 12, cy_dot - 12, width // 2 + 12, cy_dot + 12), fill=ACCENT_YELLOW)

        # Oversized ultra-subtle watermark word behind the lower caption area
        wm = _pick_watermark(scene, headline)
        wm_font = _load_font("heavy", 210)
        wm_w = draw.textlength(wm, font=wm_font)
        while wm_w > width * 1.12 and wm_font.size > 120:
            wm_font = _load_font("heavy", wm_font.size - 14)
            wm_w = draw.textlength(wm, font=wm_font)
        wm_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(wm_layer).text(
            ((width - wm_w) / 2, 1465),
            wm,
            font=wm_font,
            fill=theme["watermark"],
        )
        # Keep watermark strictly outside the transparent video viewport hole.
        if cutout_viewport:
            alpha_wm = wm_layer.getchannel("A")
            alpha_wm.paste(0, (vx, vy, vx + vw, vy + vh))
            wm_layer.putalpha(alpha_wm)
        canvas = Image.alpha_composite(canvas, wm_layer)
        draw = ImageDraw.Draw(canvas)

        # Footer (clean tracked attribution + vertical barcode)
        footer_y = height - 128
        ft_font = _load_font("mono_bold", 17)
        footer_text = (
            f"FIG. {fig_num}  ·  SOURCE: {source_name.upper()}"
            if source_name
            else f"FIG. {fig_num}  ·  {CHANNEL_NAME.upper()}"
        )
        draw.text((margin, footer_y), footer_text[:52], font=ft_font, fill=theme["subtle"])
        _draw_barcode(draw, width - margin, footer_y - 2, 22, theme["barcode"], seed=index + 3)

    else:
        # --- Landscape 1920x1080 Broadcast Editorial Split ---
        left_x = margin
        left_w = vx - margin - 54

        # Chapter pill chip (drawn cleanly on top — no box ever obscures it!)
        chip_font = _load_font("mono_bold", 18)
        chip_tw = draw.textlength(chapter[:28], font=chip_font)
        chip_w = int(chip_tw + 44)
        chip_h = 40
        chip_y = 198
        draw.rounded_rectangle(
            (left_x, chip_y, left_x + chip_w, chip_y + chip_h),
            radius=20,
            fill=ACCENT_YELLOW,
        )
        draw.text((left_x + 22, chip_y + 9), chapter[:28], font=chip_font, fill=(13, 17, 23, 255))

        # Big bold display headline (left aligned, max 3 lines)
        hl_size = 64
        hl_lines = []
        hl_font = _load_font("heavy", hl_size)
        while hl_size >= 40:
            hl_font = _load_font("heavy", hl_size)
            cand = wrap(draw, headline, hl_font, left_w)
            if len(cand) <= 3:
                hl_lines = cand
                break
            hl_size -= 4
        if not hl_lines:
            hl_font = _load_font("heavy", 40)
            hl_lines = wrap(draw, headline, hl_font, left_w)[:3]
        hl_lh = int(hl_size * 1.15)
        hl_y = chip_y + chip_h + 32
        _draw_headline_with_highlight(
            draw,
            hl_lines,
            hl_font,
            hl_size,
            x_center=None,
            x_left=left_x,
            y=hl_y,
            line_height=hl_lh,
            highlight=_pick_highlight(scene, headline),
            theme=theme,
        )

        # Clean context paragraph
        ctx_end_y = hl_y + hl_lh * len(hl_lines)
        if context:
            ctx_font = _load_font("medium", 29)
            ctx_lines = wrap(draw, context, ctx_font, left_w)[:3]
            ctx_y = ctx_end_y + 36
            for i, line in enumerate(ctx_lines):
                draw.text((left_x, ctx_y + i * 40), line, font=ctx_font, fill=theme["muted"])
            ctx_end_y = ctx_y + len(ctx_lines) * 40

        # Callout metric card (if provided)
        callout = scene.get("callout")
        if isinstance(callout, dict) and callout.get("value") and callout.get("label"):
            val = str(callout["value"]).strip()[:20]
            lbl = str(callout["label"]).strip()[:64]
            c_y = min(636, ctx_end_y + 38)
            vf = _load_font("heavy", 46)
            lf = _load_font("medium", 22)
            card_h = 108
            draw.rounded_rectangle(
                (left_x, c_y, left_x + left_w, c_y + card_h),
                radius=20,
                fill=theme["card"],
                outline=theme["card_border"],
                width=2,
            )
            draw.rounded_rectangle((left_x, c_y + 18, left_x + 8, c_y + card_h - 18), radius=4, fill=ACCENT_YELLOW)
            draw.text((left_x + 28, c_y + 16), val, font=vf, fill=theme["ink"])
            lbl_x = left_x + 28 + int(draw.textlength(val, font=vf)) + 24
            lbl_max_w = max(120, left_x + left_w - lbl_x - 20)
            for li, lline in enumerate(wrap(draw, lbl, lf, lbl_max_w)[:2]):
                draw.text((lbl_x, c_y + 30 + li * 28), lline, font=lf, fill=theme["muted"])

        # Right-side shadow + offset yellow plate + viewport
        shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        ImageDraw.Draw(shadow_layer).rounded_rectangle(
            (vx + 6, vy + 18, vx + vw + 18, vy + vh + 24),
            radius=radius,
            fill=theme["shadow"],
        )
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18))
        canvas = Image.alpha_composite(canvas, shadow_layer)
        draw = ImageDraw.Draw(canvas)

        draw.rounded_rectangle(
            (vx + 12, vy + 12, vx + vw + 12, vy + vh + 12),
            radius=radius,
            fill=ACCENT_YELLOW,
        )

        if cutout_viewport:
            mask = _rounded_mask(vw, vh, radius)
            inv_mask = mask.point(lambda p: 255 - p)
            alpha_ch = canvas.getchannel("A")
            from PIL import ImageChops
            punched = ImageChops.multiply(alpha_ch.crop((vx, vy, vx + vw, vy + vh)), inv_mask)
            alpha_ch.paste(punched, (vx, vy))
            canvas.putalpha(alpha_ch)
            draw = ImageDraw.Draw(canvas)
            draw.rounded_rectangle((vx, vy, vx + vw, vy + vh), radius=radius, outline=ACCENT_YELLOW, width=4)
        else:
            draw.rounded_rectangle(
                (vx, vy, vx + vw, vy + vh),
                radius=radius,
                fill=theme["card"],
                outline=ACCENT_YELLOW,
                width=4,
            )

        if source_name:
            _draw_source_badge(draw, vx + 22, vy + vh - 22, source_name, theme, size=19)

        # Oversized subtle watermark word tucked low-left behind captions
        wm = _pick_watermark(scene, headline)
        wm_font = _load_font("heavy", 190)
        wm_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        wm_draw = ImageDraw.Draw(wm_layer)
        wm_w = wm_draw.textlength(wm, font=wm_font)
        wm_draw.text(((width - wm_w) / 2, 810), wm, font=wm_font, fill=theme["watermark"])
        canvas = Image.alpha_composite(canvas, wm_layer)
        draw = ImageDraw.Draw(canvas)

        # Subtle separator rule above caption band
        draw.line((margin, 816, width - margin, 816), fill=theme["divider"], width=1)

        # Footer
        footer_y = height - 66
        ft_font = _load_font("mono_bold", 16)
        footer_text = (
            f"FIG. {fig_num} / {fig_total}  ·  SOURCE: {source_name.upper()}"
            if source_name
            else f"FIG. {fig_num} / {fig_total}  ·  {CHANNEL_NAME.upper()}"
        )
        draw.text((margin, footer_y), footer_text[:72], font=ft_font, fill=theme["subtle"])
        _draw_barcode(draw, width - margin, footer_y - 2, 20, theme["barcode"], seed=index + 5)

    return canvas


def make_editorial_overlay(
    video_title: str,
    scene: dict[str, Any],
    width: int,
    height: int,
    portrait: bool,
    path: Path,
    index: int = 0,
    total: int = 0,
) -> None:
    """Save the editorial overlay PNG (transparent viewport cutout for live video)."""
    canvas = _draw_scene_canvas(
        video_title,
        scene,
        width,
        height,
        portrait,
        index=index,
        total=total,
        cutout_viewport=True,
    )
    canvas.save(path)


def make_caption(text: str, width: int, height: int, portrait: bool, path: Path) -> None:
    """Render a crisp single static caption overlay (kept for compatibility/tests)."""
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    size = 58 if portrait else 44
    font = _load_font("bold", size)
    lines = wrap(draw, text, font, int(width * (0.84 if portrait else 0.72)))
    line_height = int(size * 1.28)
    block_height = line_height * len(lines)
    center_y = int(height * (0.76 if portrait else 0.84))
    top = center_y - block_height // 2
    widest = max((draw.textlength(line, font=font) for line in lines), default=0)
    pad = 26
    draw.rounded_rectangle(
        (
            (width - widest) / 2 - pad,
            top - pad // 2,
            (width + widest) / 2 + pad,
            top + block_height + pad // 2,
        ),
        radius=20,
        fill=(9, 11, 16, 215),
    )
    for idx, line in enumerate(lines):
        lw = draw.textlength(line, font=font)
        draw.text(((width - lw) / 2, top + idx * line_height), line, font=font, fill="white")
    image.save(path)


# --- Dynamic Word-Synced Caption Strip (Zero Overlap!) -------------------------

def _group_caption_chunks(
    words: list[voice_module.WordTiming],
    portrait: bool,
) -> list[list[voice_module.WordTiming]]:
    """Group spoken words into punchy, easy-to-read phrases like the Reference reels."""
    if not words:
        return []
    max_words = 3 if portrait else 5
    max_chars = 20 if portrait else 36
    chunks: list[list[voice_module.WordTiming]] = []
    current: list[voice_module.WordTiming] = []
    char_len = 0
    for w in words:
        token = w.word.strip()
        if not token:
            continue
        added = len(token) + (1 if current else 0)
        if current and (len(current) >= max_words or char_len + added > max_chars):
            chunks.append(current)
            current = [w]
            char_len = len(token)
        else:
            current.append(w)
            char_len += added
        # Break naturally on sentence/clause punctuation.
        if re.search(r"[.!?]$", token) or (len(current) >= 2 and re.search(r"[,;:—]$", token)):
            chunks.append(current)
            current = []
            char_len = 0
    if current:
        chunks.append(current)
    return chunks


def _render_caption_chunk_png(
    chunk: list[voice_module.WordTiming],
    active_index: int,
    strip_w: int,
    strip_h: int,
    portrait: bool,
    theme: dict[str, Any],
    out_path: Path,
) -> None:
    """Render one crisp word-highlighted caption phrase using Pillow exact metrics."""
    img = Image.new("RGBA", (strip_w, strip_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    tokens = [w.word.strip() for w in chunk]
    base_size = 64 if portrait else 46
    max_w = int(strip_w * 0.90)
    font = _load_font("heavy" if portrait else "bold", base_size)
    while base_size > (38 if portrait else 30):
        font = _load_font("heavy" if portrait else "bold", base_size)
        if draw.textlength(" ".join(tokens), font=font) <= max_w:
            break
        base_size -= 2

    space_w = draw.textlength(" ", font=font)
    word_widths = [draw.textlength(t, font=font) for t in tokens]
    total_w = sum(word_widths) + space_w * max(0, len(tokens) - 1)
    start_x = (strip_w - total_w) / 2
    y = (strip_h - int(base_size * 1.25)) // 2

    cursor = start_x
    for idx, (token, tw) in enumerate(zip(tokens, word_widths)):
        if idx == active_index:
            # Crisp yellow highlight pill behind active spoken word (dark ink inside = max readability!)
            pad_x, pad_y = 14 if portrait else 10, 6 if portrait else 5
            draw.rounded_rectangle(
                (
                    cursor - pad_x,
                    y + int(base_size * 0.06) - pad_y,
                    cursor + tw + pad_x,
                    y + int(base_size * 1.16) + pad_y,
                ),
                radius=14 if portrait else 10,
                fill=theme["caption_active_bg"],
            )
            draw.text((cursor, y), token, font=font, fill=theme["caption_active_text"])
        else:
            if theme["name"] == "dark":
                draw.text((cursor + 2, y + 3), token, font=font, fill=theme["caption_shadow"])
            draw.text((cursor, y), token, font=font, fill=theme["caption_base"])
        cursor += tw + space_w

    img.save(out_path)


def _build_caption_concat(
    words: list[voice_module.WordTiming],
    width: int,
    portrait: bool,
    theme: dict[str, Any],
    scene_duration: float,
    caption_dir: Path,
) -> tuple[Path | None, int]:
    """Build an FFmpeg concat manifest of crisp word-synced caption strip PNGs."""
    chunks = _group_caption_chunks(words, portrait)
    if not chunks:
        return None, 0
    caption_dir.mkdir(parents=True, exist_ok=True)
    strip_w = width
    strip_h = 180 if portrait else 130
    caption_y = 1410 if portrait else 846

    blank_path = caption_dir / "blank.png"
    Image.new("RGBA", (strip_w, strip_h), (0, 0, 0, 0)).save(blank_path)

    entries: list[tuple[Path, float]] = []
    cursor = 0.0
    frame_idx = 0

    for chunk in chunks:
        for active_idx, word in enumerate(chunk):
            w_start = max(cursor, float(word.start))
            w_end = max(w_start + 0.06, float(word.end))
            # If there is a noticeable pause before this word, show blank briefly.
            if w_start - cursor > 0.25:
                entries.append((blank_path, w_start - cursor))
                cursor = w_start
            png_path = caption_dir / f"cap_{frame_idx:03d}.png"
            _render_caption_chunk_png(chunk, active_idx, strip_w, strip_h, portrait, theme, png_path)
            seg_end = min(scene_duration, w_end)
            seg_dur = max(0.05, seg_end - cursor)
            # Hold chunk slightly until the next word in the same chunk starts.
            if active_idx + 1 < len(chunk):
                next_start = min(scene_duration, max(seg_end, float(chunk[active_idx + 1].start)))
                seg_dur = max(0.05, next_start - cursor)
            entries.append((png_path, seg_dur))
            cursor += seg_dur
            frame_idx += 1
            if cursor >= scene_duration - 0.02:
                break
        if cursor >= scene_duration - 0.02:
            break

    if cursor < scene_duration:
        entries.append((blank_path, scene_duration - cursor))

    manifest = caption_dir / "captions.txt"
    lines = ["ffconcat version 1.0"]
    for path, dur in entries:
        escaped = str(path.resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
        lines.append(f"duration {dur:.4f}")
    # Repeat final entry so FFmpeg concat honors the last duration cleanly.
    last_escaped = str(entries[-1][0].resolve()).replace("'", "'\\''")
    lines.append(f"file '{last_escaped}'")
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest, caption_y


# --- Fallback Editorial Background for Viewport --------------------------------

def _make_viewport_fallback(
    path: Path,
    vw: int,
    vh: int,
    index: int,
    theme: dict[str, Any],
    scene: dict[str, Any] | None = None,
) -> None:
    """Render a crisp editorial key-takeaway card inside the viewport when no clip truly matches."""
    is_dark = theme["name"] == "dark"
    bg_color = (16, 20, 29, 255) if is_dark else (255, 255, 255, 255)
    grid_color = (255, 255, 255, 16) if is_dark else (17, 24, 39, 14)
    ink = (248, 250, 252, 255) if is_dark else (13, 17, 23, 255)
    muted = (165, 175, 192, 255) if is_dark else (76, 86, 100, 255)
    rule_col = (255, 255, 255, 36) if is_dark else (17, 24, 39, 28)

    img = Image.new("RGBA", (vw, vh), bg_color)
    grid = Image.new("RGBA", (vw, vh), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grid)
    for x in range(0, vw, 56):
        gdraw.line((x, 0, x, vh), fill=grid_color, width=1)
    for y in range(0, vh, 56):
        gdraw.line((0, y, vw, y), fill=grid_color, width=1)
    img = Image.alpha_composite(img, grid)
    draw = ImageDraw.Draw(img, "RGBA")

    pad_x = 58
    # Top accent label row
    chapter = str((scene or {}).get("chapter") or "KEY BRIEF").strip().upper()
    chip_f = _load_font("mono_bold", 19)
    cw = int(draw.textlength(chapter[:24], font=chip_f)) + 36
    draw.rounded_rectangle((pad_x, 48, pad_x + cw, 86), radius=19, fill=ACCENT_YELLOW)
    draw.text((pad_x + 18, 56), chapter[:24], font=chip_f, fill=(13, 17, 23, 255))

    brief_f = _load_font("mono_bold", 15)
    brief_label = "VISUAL BRIEF"
    bw = draw.textlength(brief_label, font=brief_f)
    draw.text((vw - pad_x - bw, 58), brief_label, font=brief_f, fill=muted)

    draw.line((pad_x, 110, vw - pad_x, 110), fill=rule_col, width=2)

    # Big key callout or concise summary from narration
    callout = (scene or {}).get("callout")
    narration = str((scene or {}).get("narration") or "").strip()
    headline = str((scene or {}).get("headline") or "").strip()
    context = str((scene or {}).get("context") or "").strip()

    y = 140
    if isinstance(callout, dict) and callout.get("value") and callout.get("label"):
        vf = _load_font("heavy", 92)
        val = str(callout["value"]).strip()[:16]
        draw.text((pad_x, y), val, font=vf, fill=ACCENT_YELLOW if is_dark else (13, 17, 23, 255))
        y += 112
        lf = _load_font("demi", 32)
        for line in wrap(draw, str(callout["label"]), lf, vw - pad_x * 2)[:2]:
            draw.text((pad_x, y), line, font=lf, fill=ink)
            y += 42
        y += 18
    else:
        # Clean numbered takeaway / bulleted brief split cleanly on sentence boundaries.
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+", narration)
            if len(s.strip()) > 12
        ]
        points: list[str] = []
        if context:
            points.append(context)
        for s in sentences:
            if len(points) >= 3:
                break
            cleaned = s.strip()
            if cleaned.lower().rstrip(".!?") == context.lower().rstrip(".!?"):
                continue
            if cleaned.lower().rstrip(".!?") == headline.lower().rstrip(".!?"):
                continue
            # If still a single long sentence, wrap naturally instead of slicing mid-phrase.
            if len(cleaned) > 130:
                cleaned = cleaned[:127].rsplit(" ", 1)[0] + "…"
            points.append(cleaned[0].upper() + cleaned[1:])
        if not points and headline:
            points = [headline]

        pf = _load_font("demi", 30 if vw >= 900 else 26)
        num_f = _load_font("mono_bold", 20)
        for i, pt in enumerate(points[:3], 1):
            if y > vh - 110:
                break
            # Yellow index badge
            draw.rounded_rectangle((pad_x, y + 4, pad_x + 42, y + 40), radius=10, fill=ACCENT_YELLOW)
            nt = f"{i:02d}"
            ntw = draw.textlength(nt, font=num_f)
            draw.text((pad_x + 21 - ntw / 2, y + 10), nt, font=num_f, fill=(13, 17, 23, 255))
            tx = pad_x + 62
            wrapped = wrap(draw, pt, pf, vw - tx - pad_x)[:3]
            for li, line in enumerate(wrapped):
                draw.text((tx, y + li * 38), line, font=pf, fill=ink)
            y += max(56, len(wrapped) * 38 + 26)
            if i < len(points[:3]) and y < vh - 90:
                draw.line((tx, y - 12, vw - pad_x, y - 12), fill=rule_col, width=1)

    # Bottom decorative progress/waveform bar motif
    bar_y = vh - 56
    bar_count = 18
    rng = random.Random(index + 17)
    for bi in range(bar_count):
        bh = rng.randint(8, 22)
        bx = vw - pad_x - (bar_count - bi) * 10
        col = ACCENT_YELLOW if bi < 10 else rule_col
        draw.rounded_rectangle((bx, bar_y + (22 - bh), bx + 6, bar_y + 22), radius=3, fill=col)

    img.convert("RGB").save(path)


# --- Scene Renderer ------------------------------------------------------------

def render_scene(
    index: int,
    scene: dict[str, Any],
    video_title: str,
    width: int,
    height: int,
    portrait: bool,
    workdir: Path,
    used: set[str],
    voice: voice_module.VoiceResult,
    total: int,
    fps: int = RENDER_FPS,
) -> tuple[Path, float]:
    output = workdir / f"s{index:03d}.mp4"
    theme = theme_for_scene(index, portrait)

    keyword = str(scene.get("keyword") or scene.get("headline") or "technology")
    clip = find_clip(keyword, portrait, used, scene=scene)
    clip_size = video_size(clip) if clip else None
    vx, vy, vw, vh = _media_viewport(width, height, portrait, clip_size)

    # Recompute vy identical to _draw_scene_canvas so the moving footage aligns pixel-perfectly.
    if portrait:
        margin = 62
        div_y = 66 + 76
        max_hw = width - margin * 2 - 20
        headline = str(scene.get("headline") or video_title or "Tech Brief").strip()
        context = str(scene.get("context") or "").strip()
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        hl_size = 76
        hl_lines = []
        while hl_size >= 44:
            hl_font = _load_font("heavy", hl_size)
            cand = wrap(probe, headline, hl_font, max_hw)
            if len(cand) <= 2:
                hl_lines = cand
                break
            hl_size -= 4
        if not hl_lines:
            hl_lines = wrap(probe, headline, _load_font("heavy", 44), max_hw)[:2]
        hl_lh = int(hl_size * 1.12)
        hl_y = div_y + 92
        ctx_extra = 0
        if context:
            ctx_lines = wrap(probe, context, _load_font("medium", 27), max_hw - 30)[:2]
            ctx_extra = 28 + 35 * len(ctx_lines)
        actual_top_end = hl_y + hl_lh * len(hl_lines) + ctx_extra
        vy = min(660, max(vy, actual_top_end + 36))

    overlay_path = workdir / f"o{index:03d}.png"
    scene_for_overlay = (
        {**scene, "callout": None}
        if clip is None and isinstance(scene.get("callout"), dict)
        else scene
    )
    canvas = _draw_scene_canvas(
        video_title,
        scene_for_overlay,
        width,
        height,
        portrait,
        index=index,
        total=total,
        viewport=(vx, vy, vw, vh),
        cutout_viewport=True,
    )
    canvas.save(overlay_path)

    duration_value = round((voice.duration + 0.35) * fps) / fps

    caption_manifest, caption_y = _build_caption_concat(
        voice.words,
        width,
        portrait,
        theme,
        duration_value,
        workdir / f"cap_{index:03d}",
    )

    if clip:
        bg_input = ["-stream_loop", "-1", "-i", str(clip)]
    else:
        fallback_png = workdir / f"vp_{index:03d}.png"
        _make_viewport_fallback(fallback_png, vw, vh, index, theme, scene=scene)
        bg_input = ["-loop", "1", "-framerate", str(fps), "-i", str(fallback_png)]

    # Base solid color canvas -> sharp Lanczos HD clip placed strictly inside viewport ->
    # crisp editorial template overlay -> word-synced dynamic caption strip!
    bg_hex = "0x090B10" if theme["name"] == "dark" else "0xF5F6F2"
    inputs: list[str] = [
        *bg_input,
        "-loop", "1", "-framerate", str(fps), "-i", str(overlay_path),
        "-i", str(voice.path),
    ]
    filter_parts = [
        f"color=c={bg_hex}:s={width}x{height}:r={fps}:d={duration_value:.3f}[base]",
        (
            f"[0:v]fps={fps},"
            f"scale={vw}:{vh}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={vw}:{vh},"
            f"eq=contrast=1.04:saturation=1.06,"
            f"unsharp=5:5:0.4:5:5:0,"
            f"setsar=1,format=yuv420p[clip]"
        ),
        f"[base][clip]overlay={vx}:{vy}:shortest=1[staged]",
        f"[1:v]format=rgba[ov]",
        f"[staged][ov]overlay=0:0:format=auto[comp]",
    ]

    if caption_manifest is not None:
        inputs.extend(["-f", "concat", "-safe", "0", "-i", str(caption_manifest)])
        filter_parts.append(
            f"[comp][3:v]overlay=0:{caption_y}:eof_action=pass:format=auto,setsar=1,format=yuv420p[v]"
        )
    else:
        filter_parts.append("[comp]setsar=1,format=yuv420p[v]")

    filter_parts.append(
        f"[2:a]highpass=f=75,lowpass=f=14500,"
        f"equalizer=f=220:t=q:w=1:g=-1.2,equalizer=f=3200:t=q:w=1:g=1.8,"
        f"acompressor=threshold=-20dB:ratio=2.8:attack=5:release=75,"
        f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"apad,atrim=0:{duration_value:.3f}[a]"
    )

    command = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map", "[v]",
        "-map", "[a]",
        "-t", f"{duration_value:.3f}",
        "-r", str(fps),
        "-c:v", "libx264",
        "-preset", RENDER_PRESET,
        "-crf", str(RENDER_CRF),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(output),
    ]
    run(command)
    return output, duration_value


# --- Thumbnail -----------------------------------------------------------------

def make_thumbnail(title: str, path: Path, frame_path: Path | None = None) -> None:
    width, height = 1280, 720
    theme = THEMES["dark"]
    image = _draw_grid_background(width, height, theme, portrait=False)
    if frame_path and Path(frame_path).is_file():
        bg = Image.open(frame_path).convert("RGB")
        bg = ImageOps.fit(bg, (width, height), Image.Resampling.LANCZOS)
        bg = ImageEnhance.Brightness(bg).enhance(0.42)
        bg = ImageEnhance.Color(bg).enhance(1.05)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=3))
        image = Image.blend(image.convert("RGB"), bg, 0.52).convert("RGBA")
        grad = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad)
        for x in range(width):
            alpha = int(205 * max(0.0, 1.0 - x / (width * 0.92)))
            gdraw.line((x, 0, x, height), fill=(9, 11, 16, alpha))
        image = Image.alpha_composite(image, grad)

    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 14, height), fill=ACCENT_YELLOW)
    _draw_brand_wordmark(draw, 72, 52, 34, theme)

    pill = "TECH BRIEF"
    pf = _load_font("mono_bold", 20)
    pw = int(draw.textlength(pill, font=pf)) + 44
    draw.rounded_rectangle((width - 72 - pw, 48, width - 72, 92), radius=22, fill=ACCENT_YELLOW)
    draw.text((width - 72 - pw + 22, 58), pill, font=pf, fill=(13, 17, 23, 255))

    title_size = 86
    title_font = _load_font("heavy", title_size)
    while title_size >= 56:
        title_font = _load_font("heavy", title_size)
        lines = wrap(draw, title.upper(), title_font, width - 170)
        if len(lines) <= 3:
            break
        title_size -= 6
    lines = lines[:3]
    lh = int(title_size * 1.12)
    top = (height - lh * len(lines)) // 2 + 24
    for idx, line in enumerate(lines):
        ly = top + idx * lh
        if idx == len(lines) - 1:
            bbox = draw.textbbox((78, ly), line, font=title_font)
            draw.rounded_rectangle(
                (bbox[0] - 18, bbox[1] - 10, bbox[2] + 18, bbox[3] + 12),
                radius=14,
                fill=ACCENT_YELLOW,
            )
            draw.text((78, ly), line, font=title_font, fill=(13, 17, 23, 255))
        else:
            draw.text((78, ly), line, font=title_font, fill="white")

    draw.text((78, height - 86), "EXPLAINED IN 60 SECONDS", font=_load_font("mono_bold", 20), fill=theme["muted"])
    _draw_barcode(draw, width - 72, height - 88, 22, theme["barcode"], seed=9)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path, quality=94)


def margin_right(width: int) -> int:
    return 76


# --- Final Assembly ------------------------------------------------------------

def _assemble(
    parts: list[Path],
    durations: list[float],
    output: Path,
    transition: str,
    fps: int,
    music: Path | None,
    sfx: Path | None,
    total_duration: float,
) -> Path:
    count = len(parts)
    if transition not in {"fade", "wipeleft", "wiperight", "slideleft", "circleopen", "zoomin", "smoothleft", "smoothright"}:
        transition = "fade"
    transition_seconds = 0.24 if transition == "fade" else 0.30
    inputs: list[str] = []
    for part in parts:
        inputs.extend(["-i", str(part)])
    filter_parts: list[str] = []

    # Normalize every input video stream identically before xfade to prevent chroma/SAR glitches.
    for i in range(count):
        filter_parts.append(
            f"[{i}:v]settb=AVTB,fps={fps},setsar=1,format=yuv420p[nv{i}]"
        )
        filter_parts.append(
            f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[na{i}]"
        )

    lufs = TARGET_LUFS or "-14"
    if count == 1:
        filter_parts.append(
            f"[nv0]fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.0, total_duration - 0.5):.3f}:d=0.5,"
            f"drawbox=x=0:y=ih-8:w='iw*min(1,t/{total_duration:.3f})':h=8:"
            f"color=0xFFD426@1.0:t=fill[vout]"
        )
        filter_parts.append(
            f"[na0]apad,atrim=0:{total_duration:.3f},"
            f"loudnorm=I={lufs}:TP=-1.0:LRA=9,aresample=48000,alimiter=limit=0.95[aout]"
        )
    else:
        prev_v = "nv0"
        prev_a = "na0"
        cumulative = durations[0]
        for index in range(1, count):
            offset = max(0.0, cumulative - transition_seconds * index)
            filter_parts.append(
                f"[{prev_v}][nv{index}]xfade=transition={transition}:"
                f"duration={transition_seconds}:offset={offset:.3f}[v{index}]"
            )
            filter_parts.append(
                f"[{prev_a}][na{index}]acrossfade=d={transition_seconds}:"
                f"c1=tri:c2=tri[a{index}]"
            )
            cumulative += durations[index]
            prev_v = f"v{index}"
            prev_a = f"a{index}"
        filter_parts.append(
            f"[v{count - 1}]fps={fps},format=yuv420p,"
            f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.0, total_duration - 0.5):.3f}:d=0.5,"
            f"drawbox=x=0:y=ih-8:w='iw*min(1,t/{total_duration:.3f})':h=8:"
            f"color=0xFFD426@1.0:t=fill[vout]"
        )
        if music is not None and sfx is not None:
            inputs.extend(["-i", str(music), "-i", str(sfx)])
            filter_parts.extend(
                [
                    # CRITICAL: asplit=2 prevents sidechaincompress from starving the narration stream!
                    f"[a{count - 1}]asplit=2[vsc][vmain]",
                    f"[{count}:a]volume=0.07,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[music]",
                    f"[{count + 1}:a]volume=0.18,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[sfx]",
                    f"[music][vsc]sidechaincompress=threshold=0.05:ratio=4:attack=15:release=300[music_duck]",
                    f"[vmain][music_duck][sfx]amix=inputs=3:duration=first:normalize=0[mix]",
                    f"[mix]apad,atrim=0:{total_duration:.3f},loudnorm=I={lufs}:TP=-1.5:LRA=9,aresample=48000,alimiter=limit=0.95[aout]",
                ]
            )
        else:
            filter_parts.append(
                f"[a{count - 1}]apad,atrim=0:{total_duration:.3f},loudnorm=I={lufs}:TP=-1.0:LRA=9,aresample=48000,alimiter=limit=0.95[aout]"
            )

    command = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{total_duration:.3f}",
        "-r", str(fps),
        "-c:v", "libx264",
        "-preset", RENDER_PRESET,
        "-crf", str(RENDER_CRF),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(output),
    ]
    run(command)
    return output


def render_video(
    video: dict[str, Any],
    output_dir: Path,
    force: bool = False,
    keep_work: bool = False,
) -> Path:
    """Render a video object with id, kind, title, and scenes into output_dir."""
    video_id = video.get("id")
    if not isinstance(video_id, str) or not video_id:
        raise ValueError("Video must have a non-empty id")
    scenes = video.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError(f"Video {video_id} must have a non-empty scenes array")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("FFmpeg and ffprobe must be installed and available on PATH")
    output_dir.mkdir(parents=True, exist_ok=True)
    final = output_dir / f"{video_id}.mp4"
    if final.exists() and not force:
        print(f"  = {final.name} already exists, skipping")
        return final
    portrait = video.get("kind") == "short"
    width, height = (1080, 1920) if portrait else (1920, 1080)
    workdir = output_dir / f"_work_{video_id}"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir()
    parts: list[Path] = []
    durations: list[float] = []
    used: set[str] = set()
    video_title = str(video.get("title", "Tech Brief"))

    refs = voice_module.ensure_reference_voices()
    print(f"  | personal voice: {', '.join(path.name for path in refs)}")

    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict) or not scene.get("narration"):
            raise ValueError(f"Video {video_id}: scene {index + 1} has no narration")
        print(f"  Scene {index + 1}/{len(scenes)}")
        voice = voice_module.synth_scene(
            str(scene["narration"]),
            workdir / f"a{index:03d}.wav",
            mode=voice_module.engine_mode(),
        )
        part, scene_duration = render_scene(
            index,
            scene,
            video_title,
            width,
            height,
            portrait,
            workdir,
            used,
            voice,
            len(scenes),
        )
        parts.append(part)
        durations.append(scene_duration)

    transition_seconds = 0.24 if TRANSITION == "fade" else 0.30
    total_duration = sum(durations) - transition_seconds * max(0, len(parts) - 1)
    music = sfx = None
    if MUSIC_BED and total_duration > 8:
        music = workdir / "music.wav"
        sfx = workdir / "sfx.wav"
        boundaries = [sum(durations[:index]) - transition_seconds * index for index in range(1, len(parts))]
        print(f"  | audio bed: {total_duration:.1f}s")
        audio_bed.build_music(music, total_duration)
        audio_bed.build_sfx(sfx, total_duration, boundaries)

    _assemble(parts, durations, final, TRANSITION, RENDER_FPS, music, sfx, total_duration)

    thumb = output_dir / f"{video_id}_thumb.jpg"
    frame = workdir / "thumbnail.jpg"
    run(
        [
            "ffmpeg",
            "-v", "error",
            "-y",
            "-ss", f"{min(6.0, max(0.5, total_duration * 0.10)):.2f}",
            "-i", str(final),
            "-frames:v", "1",
            "-q:v", "2",
            str(frame),
        ]
    )
    make_thumbnail(str(video.get("title", "Tech Brief")), thumb, frame)
    if not keep_work:
        shutil.rmtree(workdir, ignore_errors=True)
    print(f"  Done: {final.name} ({duration(final):.0f}s, {duration(final) / 60:.2f} min)")
    return final
