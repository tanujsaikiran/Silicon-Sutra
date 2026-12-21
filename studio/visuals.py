"""Visual Intelligence Engine.

Provider adapters (Pixabay video/image, Pexels video/image, local library,
original graphics / optional AI illustration), relevance scoring, semantic
reranking, dedupe, caching, downloads and attribution.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

import requests
from PIL import Image, ImageOps

import config
from studio import gemini, graphics, store
from studio.util import (
    aspect_label,
    atomic_write_json,
    clamp,
    digest,
    media_duration,
    probe,
    read_json,
    run,
    slug,
    tokenize,
    unique,
)

AFTER = None  # placeholder to keep import ordering obvious

JUNK_TAGS = {
    "cartoon", "animation", "animated", "3d render", "illustration", "drawing",
    "anime", "sketch", "cgi", "render", "emoji", "meme", "strawberry", "fruit",
    "vegetable", "flower", "cat", "dog", "kitten", "puppy", "wedding",
    "birthday", "santa", "christmas", "easter", "alien", "ufo", "dragon",
    "unicorn", "zombie", "monster", "planet", "nebula", "galaxy", "noise",
    "static", "tv static", "glitch", "vhs", "confetti", "fireworks",
    "quarantine", "biohazard", "covid", "coronavirus", "vaccine", "wine",
    "champagne", "beer", "guitar", "violin", "trumpet", "saxophone",
    "green screen", "chroma", "subscribe", "intro", "outro", "logo reveal",
    "lower third", "template", "monkey", "primate", "langur", "ape",
    "wildlife", "animal", "zoo", "castle", "cathedral", "ski lift", "skiing",
    "crescent moon", "moonlight", "candle", "candlelight", "egg", "yolk",
    "breakfast", "picnic", "beach", "seaside", "waterfall", "wedding dress",
}

FACE_TAGS = {
    "face", "portrait", "headshot", "selfie", "model", "celebration", "smiling",
    "man", "woman", "person", "people", "human", "girl", "boy", "businessman",
    "businesswoman",
}

PROVIDER_LABEL = {
    "pixabay": "Pixabay",
    "pexels": "Pexels",
    "local": "Local library",
    "silicon_sutra": "Silicon Sutra original",
    "gemini": "Gemini AI illustration",
}

LICENSES = {
    "pixabay": "Pixabay Content License",
    "pexels": "Pexels License",
    "local": "Local licensed media",
    "silicon_sutra": "Original Silicon Sutra graphic",
    "gemini": "AI-generated illustration",
}

SEARCH_CACHE = config.STUDIO_CACHE / "search"
SEARCH_CACHE.mkdir(parents=True, exist_ok=True)


# --- Cache / HTTP -------------------------------------------------------------


def _cache_file(key: str) -> Path:
    return SEARCH_CACHE / f"{digest(key, 32)}.json"


def _cached_search(key: str, fetch: Callable[[], Any]) -> Any:
    path = _cache_file(key)
    ttl = max(1, config.VISUAL_CACHE_HOURS) * 3600
    if path.exists():
        cached = read_json(path)
        if isinstance(cached, dict) and time.time() - float(cached.get("ts") or 0) < ttl:
            return cached.get("data")
    data = fetch()
    atomic_write_json(path, {"ts": time.time(), "key": key, "data": data})
    return data


def _http_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 2,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout)
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("provider returned non-object JSON")
            return data
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"Request failed: {last_error}")


# --- Provider adapters --------------------------------------------------------


def _pixabay_video_file(videos: dict[str, Any], portrait: bool) -> dict[str, Any] | None:
    target_w, target_h = (1080, 1920) if portrait else (1920, 1080)
    candidates: list[tuple[float, dict[str, Any]]] = []
    for tier in ("large", "medium", "small", "tiny"):
        info = videos.get(tier)
        if not isinstance(info, dict) or not info.get("url"):
            continue
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
        if max(width, height) < 720:
            continue
        same_orientation = (height > width) if portrait else (width >= height)
        size_penalty = abs(width - target_w) / 100 + abs(height - target_h) / 100
        tier_bonus = {"large": 0.0, "medium": 0.4, "small": 1.4, "tiny": 3.0}.get(tier, 2.0)
        score = size_penalty + tier_bonus + (0.0 if same_orientation else 2.2)
        candidates.append((score, {**info, "tier": tier}))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def fetch_pixabay_videos(query: str, portrait: bool) -> list[dict[str, Any]]:
    key = config.PIXABAY_API_KEY
    if not key:
        return []
    data = _http_json(
        "https://pixabay.com/api/videos/",
        params={
            "key": key,
            "q": query[:100],
            "video_type": "film",
            "per_page": 30,
            "safesearch": "true",
            "order": "popular",
        },
    )
    assets: list[dict[str, Any]] = []
    for hit in data.get("hits", []):
        if not isinstance(hit, dict) or hit.get("id") is None:
            continue
        if str(hit.get("type") or "film").lower() != "film":
            continue
        file_info = _pixabay_video_file(hit.get("videos") or {}, portrait)
        if not file_info:
            continue
        tags = [t.strip() for t in str(hit.get("tags") or "").split(",") if t.strip()]
        preview = _pixabay_video_file(hit.get("videos") or {}, portrait)
        # Prefer a lighter file for in-browser preview.
        videos = hit.get("videos") or {}
        if isinstance(videos.get("medium"), dict) and videos["medium"].get("url"):
            preview = videos["medium"]
        elif isinstance(videos.get("small"), dict) and videos["small"].get("url"):
            preview = videos["small"]
        asset = {
            "asset_id": f"pixabay:video:{hit['id']}",
            "provider": "pixabay",
            "kind": "video",
            "title": str(hit.get("heading") or hit.get("name") or hit.get("tags") or "Stock footage")[:140],
            "description": str(hit.get("description") or "")[:400],
            "tags": tags,
            "preview_url": str(preview.get("url") or ""),
            "poster_url": str(preview.get("thumbnail") or file_info.get("thumbnail") or ""),
            "download_url": str(file_info.get("url") or ""),
            "width": int(file_info.get("width") or 0),
            "height": int(file_info.get("height") or 0),
            "duration": float(hit.get("duration") or 0),
            "downloads": int(hit.get("downloads") or 0),
            "likes": int(hit.get("likes") or 0),
            "is_ai_generated": bool(hit.get("isAiGenerated")),
            "is_low_quality": bool(hit.get("isLowQuality")),
            "provider_rank": None,
            "attribution": {
                "provider": "pixabay",
                "author": str(hit.get("user") or "Pixabay contributor"),
                "page_url": str(hit.get("pageURL") or ""),
                "license": LICENSES["pixabay"],
            },
            "source_query": query,
            "fetched_at": time.time(),
        }
        if asset["width"] and asset["height"]:
            assets.append(asset)
    return assets


def fetch_pixabay_images(query: str, portrait: bool) -> list[dict[str, Any]]:
    key = config.PIXABAY_API_KEY
    if not key:
        return []
    params: dict[str, Any] = {
        "key": key,
        "q": query[:100],
        "image_type": "photo",
        "per_page": 30,
        "safesearch": "true",
        "order": "popular",
    }
    if portrait:
        params["orientation"] = "vertical"
    else:
        params["orientation"] = "horizontal"
    data = _http_json("https://pixabay.com/api/", params=params)
    assets: list[dict[str, Any]] = []
    for hit in data.get("hits", []):
        if not isinstance(hit, dict) or hit.get("id") is None:
            continue
        tags = [t.strip() for t in str(hit.get("tags") or "").split(",") if t.strip()]
        download = str(hit.get("largeImageURL") or hit.get("webformatURL") or "")
        preview = str(hit.get("largeImageURL") or hit.get("webformatURL") or "")
        if not download:
            continue
        assets.append(
            {
                "asset_id": f"pixabay:image:{hit['id']}",
                "provider": "pixabay",
                "kind": "image",
                "title": " · ".join(tags[:4]) or "Stock photograph",
                "description": str(hit.get("tags") or "")[:300],
                "tags": tags,
                "preview_url": preview,
                "download_url": download,
                "width": int(hit.get("imageWidth") or 0),
                "height": int(hit.get("imageHeight") or 0),
                "duration": 0.0,
                "downloads": int(hit.get("downloads") or 0),
                "likes": int(hit.get("likes") or 0),
                "is_ai_generated": False,
                "is_low_quality": False,
                "attribution": {
                    "provider": "pixabay",
                    "author": str(hit.get("user") or "Pixabay contributor"),
                    "page_url": str(hit.get("pageURL") or ""),
                    "license": LICENSES["pixabay"],
                },
                "source_query": query,
                "fetched_at": time.time(),
            }
        )
    return assets


def _pexels_video_file(video: dict[str, Any], portrait: bool) -> dict[str, Any] | None:
    target_w = 1080
    files: list[tuple[float, dict[str, Any]]] = []
    for file in video.get("video_files") or []:
        if not isinstance(file, dict) or file.get("file_type") != "video/mp4" or not file.get("link"):
            continue
        width = int(file.get("width") or 0)
        height = int(file.get("height") or 0)
        if max(width, height) < 720:
            continue
        same_orientation = (height > width) if portrait else (width >= height)
        score = abs(width - target_w) / 200 + (0.0 if same_orientation else 2.5)
        if width > 2200:
            score += 1.2
        files.append((score, file))
    if not files:
        return None
    files.sort(key=lambda item: item[0])
    return files[0][1]


def fetch_pexels_videos(query: str, portrait: bool) -> list[dict[str, Any]]:
    key = config.PEXELS_API_KEY
    if not key:
        return []
    data = _http_json(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": key},
        params={
            "query": query[:100],
            "orientation": "portrait" if portrait else "landscape",
            "per_page": 20,
            "size": "medium",
        },
    )
    assets: list[dict[str, Any]] = []
    for video in data.get("videos", []):
        if not isinstance(video, dict) or video.get("id") is None:
            continue
        file_info = _pexels_video_file(video, portrait)
        if not file_info:
            continue
        user = video.get("user") if isinstance(video.get("user"), dict) else {}
        videos = video.get("video_files") or []
        preview_link = file_info.get("link")
        for candidate in videos:
            if candidate.get("width") == 1280 and candidate.get("file_type") == "video/mp4":
                preview_link = candidate.get("link")
                break
        assets.append(
            {
                "asset_id": f"pexels:video:{video['id']}",
                "provider": "pexels",
                "kind": "video",
                "title": f"{query.title()} · Pexels",
                "description": "",
                "tags": [query],
                "preview_url": str(preview_link or ""),
                "poster_url": str(video.get("image") or ""),
                "download_url": str(file_info.get("link") or ""),
                "width": int(file_info.get("width") or 0),
                "height": int(file_info.get("height") or 0),
                "duration": float(video.get("duration") or 0),
                "downloads": 0,
                "likes": 0,
                "is_ai_generated": False,
                "is_low_quality": False,
                "attribution": {
                    "provider": "pexels",
                    "author": str(user.get("name") or "Pexels contributor"),
                    "page_url": str(video.get("url") or ""),
                    "license": LICENSES["pexels"],
                },
                "source_query": query,
                "fetched_at": time.time(),
            }
        )
    return assets


def fetch_pexels_images(query: str, portrait: bool) -> list[dict[str, Any]]:
    key = config.PEXELS_API_KEY
    if not key:
        return []
    data = _http_json(
        "https://api.pexels.com/v1/search",
        headers={"Authorization": key},
        params={
            "query": query[:100],
            "orientation": "portrait" if portrait else "landscape",
            "per_page": 20,
        },
    )
    assets: list[dict[str, Any]] = []
    for photo in data.get("photos", []):
        if not isinstance(photo, dict) or photo.get("id") is None:
            continue
        src = photo.get("src") if isinstance(photo.get("src"), dict) else {}
        download = str(src.get("original") or src.get("large2x") or src.get("large") or "")
        if not download:
            continue
        alt = str(photo.get("alt") or "").strip()
        assets.append(
            {
                "asset_id": f"pexels:image:{photo['id']}",
                "provider": "pexels",
                "kind": "image",
                "title": (alt or f"{query.title()} · Pexels")[:140],
                "description": alt[:300],
                "tags": [part.strip() for part in re.split(r"[,|]", alt) if part.strip()][:8] + [query],
                "preview_url": str(src.get("large") or src.get("portrait") or download),
                "download_url": download,
                "width": int(photo.get("width") or 0),
                "height": int(photo.get("height") or 0),
                "duration": 0.0,
                "downloads": 0,
                "likes": 0,
                "is_ai_generated": False,
                "is_low_quality": False,
                "attribution": {
                    "provider": "pexels",
                    "author": str(photo.get("photographer") or "Pexels contributor"),
                    "page_url": str(photo.get("url") or ""),
                    "license": LICENSES["pexels"],
                },
                "source_query": query,
                "fetched_at": time.time(),
            }
        )
    return assets


def _local_library() -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    folders = [config.MEDIA / "local", config.FOOTAGE_DIR]
    for folder in folders:
        if not folder.exists():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".jpg", ".jpeg", ".png", ".webp"}:
                continue
            kind = "video" if path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"} else "image"
            sidecar = path.with_suffix(".json")
            meta = read_json(sidecar, {}) if sidecar.exists() else {}
            tags = list(meta.get("tags") or []) + [part for part in re.split(r"[_\-\s]+", path.stem) if part]
            asset_id = f"local:{digest(str(path.resolve()), 16)}"
            assets.append(
                {
                    "asset_id": asset_id,
                    "provider": "local",
                    "kind": kind,
                    "title": str(meta.get("title") or path.stem.replace("_", " "))[:140],
                    "description": str(meta.get("description") or "")[:300],
                    "tags": unique([str(tag) for tag in tags])[:12],
                    "preview_url": f"/api/media/{quote(asset_id)}/file",
                    "download_url": "",
                    "local_path": store.relative_path(path),
                    "width": 0,
                    "height": 0,
                    "duration": 0.0,
                    "downloads": 0,
                    "likes": 0,
                    "is_ai_generated": False,
                    "is_low_quality": False,
                    "attribution": {
                        "provider": "local",
                        "author": str(meta.get("author") or "Local media library"),
                        "page_url": str(meta.get("page_url") or ""),
                        "license": str(meta.get("license") or LICENSES["local"]),
                    },
                    "fetched_at": time.time(),
                }
            )
    return assets


def fetch_local(query: str, portrait: bool) -> list[dict[str, Any]]:
    assets = _local_library()
    query_tokens = tokenize(query)
    if query_tokens:
        matched = [
            asset for asset in assets
            if query_tokens & tokenize(" ".join(asset["tags"]) + " " + asset["title"])
        ]
        if matched:
            assets = matched
    for asset in assets:
        try:
            info = probe(config.BASE / asset["local_path"])
            asset["width"] = info["width"]
            asset["height"] = info["height"]
            asset["duration"] = info["duration"]
        except Exception:
            pass
    return assets


# --- AI / original graphics ---------------------------------------------------


def _generated_asset(
    project: dict[str, Any],
    scene: dict[str, Any],
    kind: str,
    *,
    fallback: bool = False,
) -> dict[str, Any]:
    portrait = project.get("format") != "long"
    width = config.STUDIO_WIDTH if portrait else 1920
    height = config.STUDIO_HEIGHT if portrait else 1080
    signature = digest(
        json.dumps(
            {
                "scene": scene.get("caption"),
                "query": scene.get("primary_search_query"),
                "keywords": scene.get("keywords"),
                "description": scene.get("visual_description"),
                "chart": scene.get("chart_data"),
                "location": scene.get("location"),
                "kind": kind,
                "fallback": fallback,
                "width": width,
                "height": height,
                "art_version": 3,
            },
            sort_keys=True,
            ensure_ascii=False,
        ),
        16,
    )
    generated_dir = config.MEDIA / "generated"
    generated_dir.mkdir(parents=True, exist_ok=True)

    provider = "silicon_sutra"
    ai_generated = False
    label = kind
    if kind == "illustration" and config.GEMINI_IMAGE_MODEL and not fallback:
        ai_path = generated_dir / f"{signature}_ai.png"
        if not ai_path.exists():
            prompt = (
                "Premium editorial technology illustration for a technology news reel. "
                f"Topic: {scene.get('visual_description') or scene.get('caption')}. "
                f"Keywords: {', '.join(scene.get('keywords') or [])}. "
                "Abstract conceptual illustration, cinematic navy and electric blue "
                "palette with cyan and small warm yellow accents, soft volumetric light, "
                "clean composition with empty dark space for text, no text, no logos, "
                "no real person likeness, no fake news photograph, no screenshots. "
                + ("Vertical 9:16." if portrait else "Widescreen 16:9.")
            )
            if gemini.generate_image(prompt, ai_path):
                try:
                    with Image.open(ai_path) as image:
                        image = ImageOps.fit(image.convert("RGB"), (width, height), Image.Resampling.LANCZOS)
                        image.save(ai_path, quality=94)
                except Exception:
                    ai_path.unlink(missing_ok=True)
        if ai_path.exists():
            path = ai_path
            provider = "gemini"
            ai_generated = True
            label = "ai_illustration"
    if provider == "silicon_sutra":
        path = generated_dir / f"{signature}_{kind}{'_fallback' if fallback else ''}.png"
        if not path.exists():
            graphics.make_scene_graphic(
                scene,
                path,
                width,
                height,
                kind="illustration" if kind == "illustration" else kind,
            )
    asset_id = f"{provider}:graphic:{signature}"
    if provider == "silicon_sutra" and fallback:
        asset_id = f"silicon_sutra:graphic:fallback:{signature}"
    asset = {
        "asset_id": asset_id,
        "provider": provider,
        "kind": "graphic",
        "subtype": label,
        "title": str(scene.get("caption") or scene.get("primary_search_query") or "Original graphic")[:140],
        "description": str(scene.get("visual_description") or "")[:300],
        "tags": [str(item) for item in scene.get("keywords") or []][:8],
        "preview_url": f"/api/media/{quote(asset_id)}/file",
        "download_url": "",
        "local_path": store.relative_path(path),
        "width": width,
        "height": height,
        "duration": 0.0,
        "downloads": 0,
        "likes": 0,
        "is_ai_generated": ai_generated,
        "is_low_quality": False,
        "attribution": {
            "provider": provider,
            "author": "Gemini image model" if ai_generated else "Silicon Sutra design",
            "page_url": "",
            "license": LICENSES.get(provider, "Original graphic"),
        },
        "source_query": kind,
        "fetched_at": time.time(),
    }
    _ensure_thumb(asset)
    store.upsert_asset(asset)
    return asset


# --- Scoring ------------------------------------------------------------------

QUERY_MODIFIERS = {
    "cinematic", "close", "driving", "footage", "luxury", "modern", "parked",
    "shot", "team", "video", "wide",
}


def _tag_tokens(asset: dict[str, Any]) -> set[str]:
    return tokenize(" ".join(asset.get("tags") or []) + " " + str(asset.get("title") or "") + " " + str(asset.get("description") or ""))


def _heuristic_score(
    asset: dict[str, Any],
    scene: dict[str, Any],
    portrait: bool,
    used_ids: set[str],
    used_tags: list[set[str]],
) -> dict[str, Any]:
    primary = str(scene.get("primary_search_query") or "")
    alternatives = " ".join(scene.get("alternative_search_queries") or [])
    description = str(scene.get("visual_description") or "")
    keywords = " ".join(scene.get("keywords") or [])
    caption = str(scene.get("caption") or "")
    hay_text = " ".join(asset.get("tags") or []) + " " + str(asset.get("title") or "") + " " + str(asset.get("description") or "")
    hay = tokenize(hay_text)
    reasons: list[str] = []

    # Semantic relevance.
    primary_tokens = tokenize(primary)
    alt_tokens = tokenize(alternatives)
    keyword_tokens = tokenize(keywords)
    description_tokens = tokenize(description)
    caption_tokens = tokenize(caption)
    weighted: dict[str, float] = {}
    for token in primary_tokens:
        weighted[token] = weighted.get(token, 0.0) + 3.0
    for token in alt_tokens:
        weighted[token] = weighted.get(token, 0.0) + 0.7
    for token in keyword_tokens:
        weighted[token] = weighted.get(token, 0.0) + 1.6
    for token in description_tokens:
        weighted[token] = weighted.get(token, 0.0) + 0.8
    for token in caption_tokens:
        weighted[token] = weighted.get(token, 0.0) + 0.4
    total_weight = sum(weighted.values()) or 1.0
    matched_weight = sum(weight for token, weight in weighted.items() if token in hay)
    semantic_ratio = matched_weight / total_weight
    semantic = 100.0 * semantic_ratio
    primary_hits = len(primary_tokens & hay)
    core_subject_tokens = (
        primary_tokens | alt_tokens | keyword_tokens
    ) - QUERY_MODIFIERS
    subject_match = not core_subject_tokens or bool(core_subject_tokens & hay)
    if primary_tokens and primary in hay_text.lower():
        semantic += 14.0
        reasons.append("exact primary phrase found")
    elif primary_hits:
        reasons.append(f"{primary_hits}/{len(primary_tokens)} primary terms match")
    if primary_tokens and primary_hits == 0 and semantic_ratio < 0.25:
        semantic -= 30.0
    if not subject_match:
        semantic = min(semantic, 8.0)
        reasons.append("no core subject terms match the scene")
    semantic = clamp(semantic)

    # Subject accuracy.
    visual_type = str(scene.get("visual_type") or "stock_video")
    kind = str(asset.get("kind") or "")
    subject = 58.0
    if visual_type in {"stock_video", "split_screen"} and kind == "video":
        subject += 18.0
    elif visual_type == "photograph" and kind == "image":
        subject += 18.0
    elif kind == "graphic":
        subject += 6.0
    else:
        subject -= 10.0
    primary_tags = {t.strip().lower() for t in (asset.get("tags") or [])[:6]}
    primary_tokens_lower = {t.lower() for t in primary_tokens}
    tag_hits = len(primary_tags & primary_tokens_lower)
    subject += min(18.0, tag_hits * 9.0)
    if primary_tags and primary_tokens and tag_hits == 0:
        subject -= 18.0
        reasons.append("primary tags do not match the query")
    if not subject_match:
        subject = min(subject, 35.0)
    hay_lower = hay_text.lower()
    allowed_scene_text = f"{primary} {alternatives} {description} {keywords} {caption}".lower()
    junk_hits = [junk for junk in JUNK_TAGS if re.search(rf"\b{re.escape(junk)}\b", hay_lower) and junk not in allowed_scene_text]
    if junk_hits:
        subject -= min(55.0, 22.0 * len(junk_hits))
        reasons.append(f"off-topic tags: {', '.join(junk_hits[:3])}")
    constraints = " ".join(
        [
            str(scene.get("factual_visual_requirements") or ""),
            " ".join(str(item) for item in (scene.get("_do_not_depict") or [])),
        ]
    ).lower()
    if "likeness" in constraints or "do not depict" in constraints:
        face_hits = [tag for tag in FACE_TAGS if re.search(rf"\b{re.escape(tag)}\b", hay_lower)]
        if face_hits:
            subject -= 14.0
            reasons.append("contains a face while the brief restricts likeness")
    if asset.get("is_ai_generated") and visual_type in {"stock_video", "photograph", "split_screen"}:
        subject -= 30.0
        reasons.append("AI-generated media is not real footage")
    subject = clamp(subject)

    # Quality.
    width = int(asset.get("width") or 0)
    height = int(asset.get("height") or 0)
    long_edge = max(width, height)
    quality = 52.0
    if kind == "video":
        duration = float(asset.get("duration") or 0)
        if duration >= 5:
            quality += 8.0
        elif duration < 3.5:
            quality -= 30.0
        if long_edge >= 1920:
            quality += 16.0
        elif long_edge >= 1280:
            quality += 9.0
        elif long_edge < 720:
            quality -= 22.0
        downloads = int(asset.get("downloads") or 0)
        likes = int(asset.get("likes") or 0)
        quality += min(8.0, math.log10(downloads + 1) * 2.2 + math.log10(likes + 1) * 1.2)
    elif kind == "image":
        megapixels = (width * height) / 1_000_000 if width and height else 0
        if megapixels >= 4:
            quality += 24.0
        elif megapixels >= 2:
            quality += 16.0
        elif megapixels >= 1:
            quality += 8.0
        else:
            quality -= 14.0
        if asset.get("provider") in {"pixabay", "pexels"}:
            quality += 6.0
    else:
        quality += 20.0
    if asset.get("is_low_quality"):
        quality -= 45.0
        reasons.append("provider marked the clip as low quality")
    if asset.get("provider") == "local":
        quality += 8.0
    quality = clamp(quality)

    # Aspect match.
    if width and height:
        ratio = width / height
        target = 9 / 16 if portrait else 16 / 9
        if kind == "image" and visual_type == "photograph":
            # High-resolution stills can be cropped; prefer portrait but reward pixels.
            if portrait:
                aspect = 100.0 if ratio < 0.85 else (72.0 if ratio < 1.2 else 58.0)
            else:
                aspect = 100.0 if ratio > 1.2 else (72.0 if ratio > 0.85 else 58.0)
        else:
            if portrait:
                aspect = 100.0 if ratio < 0.7 else (60.0 if ratio < 1.15 else (38.0 if long_edge >= 2160 else 24.0))
            else:
                aspect = 100.0 if ratio > 1.35 else (60.0 if ratio > 0.85 else 30.0)
        if portrait and ratio > 1.2 and long_edge < 2160:
            reasons.append("landscape source will need a tight vertical crop")
    else:
        aspect = 70.0

    # Scene diversity.
    asset_id = str(asset.get("asset_id") or "")
    tags_here = _tag_tokens(asset)
    if asset_id in used_ids:
        diversity = 10.0
        reasons.append("already used in another scene")
    else:
        overlap = 0.0
        for prior in used_tags:
            if prior and tags_here:
                union = len(prior | tags_here) or 1
                overlap = max(overlap, len(prior & tags_here) / union)
        diversity = clamp(100.0 - overlap * 110.0)
        if overlap > 0.42:
            reasons.append("similar tags to an earlier scene")
    if aspect >= 95:
        reasons.append("native vertical framing" if portrait else "native widescreen framing")
    if kind == "video" and quality >= 76:
        reasons.append("HD real footage")

    total = (
        semantic * 0.38
        + subject * 0.24
        + quality * 0.16
        + aspect * 0.14
        + diversity * 0.08
    )
    return {
        "total": round(clamp(total), 1),
        "semantic": round(semantic, 1),
        "subject": round(subject, 1),
        "quality": round(quality, 1),
        "aspect": round(aspect, 1),
        "diversity": round(diversity, 1),
        "subject_match": subject_match,
        "reasons": reasons[:6],
    }


# --- Gemini semantic rerank ---------------------------------------------------

RERANK_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "scores": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "asset_id": {"type": "STRING"},
                    "score": {"type": "INTEGER"},
                    "reason": {"type": "STRING"},
                },
                "required": ["asset_id", "score", "reason"],
            },
        },
        "best_id": {"type": "STRING", "nullable": True},
        "reject_all": {"type": "BOOLEAN"},
    },
    "required": ["scores", "best_id", "reject_all"],
}


def _gemini_rerank(
    project: dict[str, Any],
    scene: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    if not config.VISUAL_RERANK or not gemini.available() or len(candidates) < 2:
        return {"scores": {}, "best_id": None, "reject_all": False, "skipped": True}
    compact = [
        {
            "asset_id": asset["asset_id"],
            "kind": asset.get("kind"),
            "provider": asset.get("provider"),
            "title": str(asset.get("title") or "")[:120],
            "tags": (asset.get("tags") or [])[:12],
            "width": asset.get("width"),
            "height": asset.get("height"),
            "duration": asset.get("duration"),
            "ai_generated": asset.get("is_ai_generated"),
        }
        for asset in candidates[:12]
    ]
    prompt = f"""You are a strict visual editor for a technology news reel. Score how
precisely each candidate asset can illustrate the narration and visual brief.

NARRATION: {scene.get('narration')}
VISUAL DESCRIPTION: {scene.get('visual_description')}
CAPTION: {scene.get('caption')}
VISUAL TYPE: {scene.get('visual_type')}
REQUIREMENTS: {scene.get('factual_visual_requirements')}

CANDIDATES:
{json.dumps(compact, ensure_ascii=False)}

RULES
- 85-100: the shot directly depicts the described subject/action and is real footage/photo.
- 60-84: genuinely relevant context, usable.
- 30-59: weak or generic, likely off-topic.
- 0-29: unrelated, misleading, wrong entity, or fabricated-looking.
- Penalise AI-generated assets used as if they were real news footage.
- Penalise a candidate whose tags mention an unrelated subject even if one word overlaps.
- Prefer portrait or high-resolution sources that can be cropped cleanly.
- Never reward a fabricated likeness of a real person or an invented event photo.
- Return one score per candidate, best_id (or null), and reject_all=true if no
  candidate reaches 55. Return JSON only.
"""
    try:
        result = gemini.generate_json(
            prompt,
            RERANK_SCHEMA,
            temperature=0.1,
            retries=2,
            timeout=60,
            cache_scope="rerank",
            project_id=project.get("id"),
        )
    except Exception as exc:
        store.log(project.get("id", ""), "visuals", f"Gemini rerank skipped: {exc}", "warn")
        return {"scores": {}, "best_id": None, "reject_all": False, "skipped": True}
    valid_ids = {asset["asset_id"] for asset in candidates}
    scores: dict[str, dict[str, Any]] = {}
    for item in result.get("scores") or []:
        if not isinstance(item, dict):
            continue
        asset_id = str(item.get("asset_id") or "")
        if asset_id not in valid_ids:
            continue
        try:
            score = int(item.get("score"))
        except (TypeError, ValueError):
            continue
        scores[asset_id] = {
            "score": max(0, min(100, score)),
            "reason": str(item.get("reason") or "")[:160],
        }
    best_id = result.get("best_id") if result.get("best_id") in valid_ids else None
    return {
        "scores": scores,
        "best_id": best_id,
        "reject_all": bool(result.get("reject_all")),
        "skipped": False,
    }


# --- Public helpers -----------------------------------------------------------


def public_asset(asset: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(asset, dict):
        return None
    public = {key: value for key, value in asset.items() if key not in {"local_path", "download_url", "thumb_path"}}
    local = store.resolve_asset_path(asset)
    asset_id = asset.get("asset_id") or ""
    public["provider_label"] = PROVIDER_LABEL.get(asset.get("provider", ""), asset.get("provider", ""))
    public["aspect"] = aspect_label(int(asset.get("width") or 0), int(asset.get("height") or 0))
    if local:
        file_url = f"/api/media/{quote(asset_id)}/file"
        public["local_url"] = file_url
        public["preview_url"] = file_url
        public["thumb_url"] = (
            f"/api/media/{quote(asset_id)}/file?thumb=1"
            if asset.get("thumb_path") and (config.BASE / asset["thumb_path"]).exists()
            else file_url
        )
    else:
        public["thumb_url"] = asset.get("poster_url") or asset.get("preview_url") or ""
    if asset.get("provider") == "local":
        public["preview_url"] = f"/api/media/{quote(asset_id)}/file"
    return public


def build_queries(scene: dict[str, Any], project: dict[str, Any] | None = None) -> list[str]:
    raw: list[str] = [str(scene.get("primary_search_query") or "")]
    scene_text = " ".join(
        str(scene.get(key) or "")
        for key in ("narration", "visual_description", "caption", "primary_search_query", "location")
    ).casefold()
    entities = (project or {}).get("research", {}).get("entities") or []
    matched_entities = []
    entity_priority = {"product": 0, "company": 1, "person": 2, "organization": 3, "location": 4, "technology": 5}
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        name = re.sub(r"\s+", " ", str(entity.get("name") or "")).strip()
        entity_type = str(entity.get("type") or "").lower()
        if (
            name
            and entity_type in entity_priority
            and len(name) > 2
            and name.casefold() in scene_text
        ):
            matched_entities.append((entity_priority[entity_type], -len(name), name))
    matched_entities.sort()
    if matched_entities and raw[0].strip():
        raw.insert(0, f"{matched_entities[0][2]} {raw[0]}")
    raw.extend(str(item) for item in scene.get("alternative_search_queries") or [])
    keyword_query = " ".join(str(item) for item in scene.get("keywords") or [] if str(item).strip())
    if keyword_query:
        raw.append(keyword_query)
    if len(matched_entities) >= 2 and raw[0].strip():
        secondary = matched_entities[1][2]
        if secondary.lower() not in raw[0].lower():
            raw.append(f"{secondary} {scene.get('primary_search_query') or ''}".strip())
    cleaned: list[str] = []
    for item in raw:
        value = re.sub(r"[^a-zA-Z0-9\s-]", " ", item or "")
        value = re.sub(r"\s+", " ", value).strip()
        if value and value.lower() not in {existing.lower() for existing in cleaned}:
            cleaned.append(value[:100])
    return cleaned[:5]


def _provider_order() -> list[str]:
    order = store.load_settings().get("provider_order") or config.STOCK_SOURCES
    return [str(item).lower() for item in order if str(item).strip()]


def _fetch_provider(provider: str, kind: str, query: str, portrait: bool) -> list[dict[str, Any]]:
    key = f"{provider}:{kind}:{query.lower()}:{'portrait' if portrait else 'landscape'}"
    try:
        return _cached_search(key, lambda: _dispatch_provider(provider, kind, query, portrait))
    except Exception as exc:
        raise RuntimeError(f"{provider} {kind} search failed for {query!r}: {exc}") from exc


def _dispatch_provider(provider: str, kind: str, query: str, portrait: bool) -> list[dict[str, Any]]:
    if provider == "pixabay":
        return fetch_pixabay_videos(query, portrait) if kind == "video" else fetch_pixabay_images(query, portrait)
    if provider == "pexels":
        return fetch_pexels_videos(query, portrait) if kind == "video" else fetch_pexels_images(query, portrait)
    if provider == "local":
        return fetch_local(query, portrait)
    return []


def _candidate_assets(
    project: dict[str, Any],
    scene: dict[str, Any],
    portrait: bool,
    *,
    expanded: bool = False,
) -> list[dict[str, Any]]:
    visual_type = str(scene.get("visual_type") or "stock_video")
    kinds = ["video"] if visual_type == "stock_video" else ["image"]
    if visual_type == "split_screen":
        kinds = ["video", "image"]
    queries = build_queries(scene, project)
    if not queries:
        return []
    by_id: dict[str, dict[str, Any]] = {}
    order = _provider_order()
    for provider in order:
        if provider not in {"pixabay", "pexels", "local"}:
            continue
        for kind in kinds:
            if provider == "pixabay" and not config.PIXABAY_API_KEY:
                continue
            if provider == "pexels" and not config.PEXELS_API_KEY:
                continue
            per_query = queries[:3] if expanded else queries[:2]
            found_any = False
            for query in per_query:
                try:
                    results = _fetch_provider(provider, kind, query, portrait)
                except Exception as exc:
                    store.log(project.get("id", ""), "visuals", str(exc), "warn")
                    continue
                for asset in results:
                    if asset["asset_id"] not in by_id:
                        by_id[asset["asset_id"]] = asset
                        found_any = True
            # Search one more fallback only when the first two queries had no results.
            if not expanded and not found_any and len(queries) > 2:
                try:
                    for asset in _fetch_provider(provider, kind, queries[2], portrait):
                        by_id.setdefault(asset["asset_id"], asset)
                except Exception as exc:
                    store.log(project.get("id", ""), "visuals", str(exc), "warn")
    return list(by_id.values())


def used_context(project: dict[str, Any], exclude_scene_id: str | None = None) -> tuple[set[str], list[set[str]]]:
    used_ids: set[str] = set()
    used_tags: list[set[str]] = []
    for scene in project.get("scenes") or []:
        if scene.get("scene_id") == exclude_scene_id:
            continue
        selected = (scene.get("visual") or {}).get("selected")
        if isinstance(selected, dict) and selected.get("asset_id"):
            used_ids.add(selected["asset_id"])
            used_tags.append(_tag_tokens(selected))
    return used_ids, used_tags


def search_scene(
    project: dict[str, Any],
    scene: dict[str, Any],
    used_ids: set[str] | None = None,
    used_tags: list[set[str]] | None = None,
    *,
    store_result: bool = True,
) -> dict[str, Any]:
    store.set_stage(project["id"], "visuals", 10, f"Searching visuals for {scene['scene_id']}")
    project_id = project["id"]
    portrait = project.get("format") != "long"
    used_ids = used_ids if used_ids is not None else set()
    used_tags = used_tags if used_tags is not None else []
    visual_type = str(scene.get("visual_type") or "stock_video")
    min_score = float(store.load_settings().get("visual_min_score", config.VISUAL_MIN_SCORE))
    research = project.get("research") or {}
    scene_for_score = {**scene, "_do_not_depict": research.get("do_not_depict") or []}
    queries = build_queries(scene, project)
    notes: list[str] = []
    candidates: list[dict[str, Any]] = []

    if visual_type in {"chart", "map", "motion_graphic"}:
        selected = _generated_asset(project, scene, visual_type)
        selected["score"] = {
            "total": 100.0, "semantic": 100.0, "subject": 100.0, "quality": 100.0,
            "aspect": 100.0, "diversity": 100.0,
            "reasons": [f"Planned {visual_type.replace('_', ' ')} generated from the scene brief"],
            "reranked": False,
        }
        result = {
            "selected": selected,
            "alternatives": [selected],
            "queries": queries,
            "search_status": "generated",
            "notes": [f"Script planned a {visual_type} visual; original graphic generated."],
            "searched_at": time.time(),
        }
        if store_result:
            _save_visual(project_id, scene["scene_id"], result)
        return result

    candidates = _candidate_assets(project, scene, portrait)
    for asset in candidates:
        asset["score"] = _heuristic_score(asset, scene_for_score, portrait, used_ids, used_tags)
    has_relevant_candidate = any(
        asset["score"]["total"] >= min_score
        and asset["score"].get("subject_match", True)
        and asset["asset_id"] not in used_ids
        for asset in candidates
    )
    if not has_relevant_candidate and len(queries) > 2:
        # Spend extra provider requests only when the primary/first alternate
        # failed the relevance bar; the remaining scene-specific fallbacks can
        # then rescue the scene before it becomes an original-graphic fallback.
        expanded = _candidate_assets(project, scene, portrait, expanded=True)
        existing_ids = {asset["asset_id"] for asset in candidates}
        candidates.extend(asset for asset in expanded if asset["asset_id"] not in existing_ids)
        for asset in candidates:
            asset["score"] = _heuristic_score(asset, scene_for_score, portrait, used_ids, used_tags)
    candidates.sort(key=lambda item: item["score"]["total"], reverse=True)
    top = candidates[:16]

    rerank = _gemini_rerank(project, scene, top[:12])
    for asset in top:
        asset["score"]["reranked"] = False
        entry = rerank.get("scores", {}).get(asset["asset_id"])
        if entry:
            heuristic_total = asset["score"]["total"]
            blended = round(heuristic_total * 0.42 + entry["score"] * 0.58, 1)
            asset["score"]["gemini"] = entry["score"]
            asset["score"]["total"] = blended
            asset["score"]["reranked"] = True
            if entry.get("reason"):
                asset["score"]["reasons"] = [f"AI editor: {entry['reason']}"] + asset["score"]["reasons"][:4]
    top.sort(key=lambda item: item["score"]["total"], reverse=True)

    usable = [
        asset for asset in top
        if asset["score"]["total"] >= min_score
        and asset["score"].get("subject_match", True)
        and asset["asset_id"] not in used_ids
    ]
    selected: dict[str, Any] | None = usable[0] if usable else None
    if rerank.get("reject_all") and selected:
        if selected["score"].get("gemini", 100) < 55:
            notes.append("AI editor rejected the top candidate; using an original graphic.")
            selected = None
    alternatives = top[: max(3, config.VISUAL_MAX_ALTERNATIVES)]

    generated_needed = selected is None
    if visual_type == "illustration":
        generated = _generated_asset(project, scene, "illustration")
        generated["score"] = {
            "total": 86.0, "semantic": 92.0, "subject": 90.0, "quality": 86.0,
            "aspect": 100.0, "diversity": 100.0,
            "reasons": ["Planned original illustration for this scene"],
            "reranked": False,
        }
        alternatives = [generated, *alternatives]
        if selected is None:
            selected = generated
            generated_needed = False

    if selected is None:
        fallback = _generated_asset(project, scene, "illustration", fallback=True)
        fallback["score"] = {
            "total": 100.0, "semantic": 100.0, "subject": 100.0, "quality": 100.0,
            "aspect": 100.0, "diversity": 100.0,
            "reasons": ["No asset cleared the relevance bar; using an original graphic"],
            "reranked": False,
        }
        if not usable:
            note = (
                "No stock asset cleared the relevance threshold; an original graphic "
                "was generated instead of unrelated footage."
            )
        else:
            note = "Best candidate was already used; an original graphic was generated."
        notes.append(note)
        selected = fallback
        alternatives = [fallback, *alternatives]
    elif selected is not None and visual_type != "illustration":
        # Ensure the generated fallback is available as an alternative.
        if not generated_needed and selected.get("kind") != "graphic":
            pass

    # Clean internal marker and persist candidate metadata for manual swaps.
    for asset in alternatives:
        asset.pop("_do_not_depict", None)
    result = {
        "selected": selected,
        "alternatives": alternatives[: max(4, config.VISUAL_MAX_ALTERNATIVES)],
        "queries": queries,
        "candidate_count": len(candidates),
        "search_status": "generated" if selected.get("kind") == "graphic" else "ready",
        "notes": notes,
        "reranked": not rerank.get("skipped", True),
        "searched_at": time.time(),
    }
    if store_result:
        _save_visual(project_id, scene["scene_id"], result)
    store.set_stage(project_id, "visuals", 100, f"Visuals ready for {scene['scene_id']}")
    return result


def _save_visual(project_id: str, scene_id: str, result: dict[str, Any]) -> None:
    def mutate(project: dict[str, Any]) -> None:
        for scene in project.get("scenes") or []:
            if scene.get("scene_id") == scene_id:
                scene["visual"] = result
                scene["qa"] = {"status": "pending", "issues": []}
                break
        project["status"] = "storyboard_ready"
        project["render"] = None
        project["timeline"] = None

    store.update_project(project_id, mutate)
    selected = result.get("selected") or {}
    store.log(
        project_id,
        "visuals",
        f"{scene_id}: selected {selected.get('asset_id') or 'none'}",
        data={
            "score": (selected.get("score") or {}).get("total"),
            "provider": selected.get("provider"),
            "candidates": result.get("candidate_count"),
        },
    )


def search_all(project: dict[str, Any]) -> dict[str, Any]:
    project_id = project["id"]
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before searching visuals")
    store.set_stage(project_id, "visuals", 4, "Searching visuals for all scenes", status="searching")
    used_ids: set[str] = set()
    used_tags: list[set[str]] = []
    for index, scene in enumerate(scenes):
        progress = int(5 + 90 * (index / max(1, len(scenes))))
        store.set_stage(project_id, "visuals", progress, f"Visual search {index + 1}/{len(scenes)}: {scene['scene_id']}")
        result = search_scene(
            project,
            scene,
            used_ids,
            used_tags,
            store_result=False,
        )
        scene["visual"] = result
        selected = result.get("selected")
        if isinstance(selected, dict) and visual_type_needs_diversity(scene):
            used_ids.add(selected["asset_id"])
            used_tags.append(_tag_tokens(selected))
    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "scenes": scenes,
                "status": "storyboard_ready",
                "timeline": None,
                "render": None,
                "qa": None,
                "error": None,
            }
        ),
    )
    store.set_stage(project_id, "visuals", 100, "Storyboard ready for review", status="storyboard_ready")
    store.log(project_id, "visuals", f"Visual search complete for {len(scenes)} scenes")
    return store.load_project(project_id)


def fallback_asset(project: dict[str, Any], scene: dict[str, Any]) -> dict[str, Any]:
    """Original branded graphic used when a selected asset cannot be used."""
    return _generated_asset(project, scene, "illustration", fallback=True)


def visual_type_needs_diversity(scene: dict[str, Any]) -> bool:
    return str(scene.get("visual_type") or "") not in {"chart", "map", "motion_graphic"}


def select_asset(project: dict[str, Any], scene_id: str, asset_id: str) -> dict[str, Any]:
    scene = next((item for item in project.get("scenes") or [] if item.get("scene_id") == scene_id), None)
    if scene is None:
        raise ValueError(f"Scene not found: {scene_id}")
    visual = scene.get("visual") or {}
    chosen: dict[str, Any] | None = None
    for asset in visual.get("alternatives") or []:
        if asset.get("asset_id") == asset_id:
            chosen = asset
            break
    if chosen is None and isinstance(visual.get("selected"), dict) and visual["selected"].get("asset_id") == asset_id:
        chosen = visual["selected"]
    if chosen is None:
        chosen = store.get_asset(asset_id)
    if chosen is None:
        raise ValueError(f"Asset not found for this scene: {asset_id}")
    store.set_stage(project["id"], "visuals", 20, "Preparing selected asset")
    local = ensure_local(chosen)
    if local:
        chosen["local_path"] = store.relative_path(local)
        chosen = store.upsert_asset(chosen)
    visual["selected"] = chosen
    visual["search_status"] = "manual" if chosen.get("provider") != "silicon_sutra" else visual.get("search_status")
    visual["selected_at"] = time.time()
    store.update_project(
        project["id"],
        lambda item: _replace_visual(item, scene_id, visual),
    )
    store.log(
        project["id"],
        "visuals",
        f"{scene_id}: manual asset selection {asset_id}",
        data={"provider": chosen.get("provider")},
    )
    return chosen


def _replace_visual(project: dict[str, Any], scene_id: str, visual: dict[str, Any]) -> None:
    for scene in project.get("scenes") or []:
        if scene.get("scene_id") == scene_id:
            scene["visual"] = visual
            scene["render"] = None
            scene["qa"] = {"status": "pending", "issues": []}
            break
    project["render"] = None
    project["qa"] = None
    project["timeline"] = None


# --- Files, downloads, thumbnails --------------------------------------------


def _safe_name(asset_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", asset_id)[:80]


def ensure_local(asset: dict[str, Any]) -> Path | None:
    local_path = asset.get("local_path")
    if local_path:
        path = Path(local_path)
        if not path.is_absolute():
            path = config.BASE / path
        if path.exists() and path.stat().st_size > 10_000:
            return path
    if asset.get("provider") == "local":
        path = store.resolve_asset_path(asset)
        return path
    download = str(asset.get("download_url") or "")
    if not download:
        return store.resolve_asset_path(asset)
    kind = str(asset.get("kind") or "video")
    suffix = ".mp4" if kind == "video" else ".jpg"
    url_path = download.split("?")[0].lower()
    for ext in (".mp4", ".mov", ".webm", ".jpg", ".jpeg", ".png", ".webp"):
        if url_path.endswith(ext):
            suffix = ext
            break
    folder = config.MEDIA / str(asset.get("provider") or "other")
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"{_safe_name(asset['asset_id'])}{suffix}"
    if destination.exists() and destination.stat().st_size > 10_000:
        asset["local_path"] = store.relative_path(destination)
        _ensure_thumb(asset)
        return destination
    tmp = destination.with_suffix(destination.suffix + ".part")
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with requests.get(download, stream=True, timeout=90, headers={"User-Agent": "SiliconSutra/1.0"}) as response:
                response.raise_for_status()
                with tmp.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=1 << 16):
                        if chunk:
                            handle.write(chunk)
            break
        except requests.RequestException as exc:
            last_error = exc
            tmp.unlink(missing_ok=True)
            time.sleep(1.2 * (attempt + 1))
    else:
        raise RuntimeError(f"Could not download {asset['asset_id']}: {last_error}")
    if not _validate_download(tmp, kind):
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded asset failed validation: {asset['asset_id']}")
    tmp.replace(destination)
    asset["local_path"] = store.relative_path(destination)
    _ensure_thumb(asset)
    store.upsert_asset(asset)
    return destination


def _validate_download(path: Path, kind: str) -> bool:
    try:
        if path.stat().st_size < 10_000:
            return False
        if kind == "video":
            info = probe(path)
            return bool(info["width"] and info["height"] and info["duration"] >= 1.0)
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            return min(image.size) >= 400
    except Exception:
        return False


def _ensure_thumb(asset: dict[str, Any]) -> None:
    path = store.resolve_asset_path(asset)
    if not path:
        return
    thumb_dir = config.MEDIA / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    thumb = thumb_dir / f"{_safe_name(asset['asset_id'])}.jpg"
    if not thumb.exists():
        try:
            if asset.get("kind") == "video":
                info = probe(path)
                duration = max(0.5, info.get("duration", 1.0))
                run(
                    [
                        "ffmpeg", "-v", "error", "-y", "-ss", f"{min(1.2, duration * 0.25):.2f}",
                        "-i", str(path), "-frames:v", "1",
                        "-vf", "scale=640:-2:flags=lanczos", "-q:v", "3", str(thumb),
                    ],
                    timeout=60,
                )
            elif asset.get("kind") == "image":
                with Image.open(path) as image:
                    image = image.convert("RGB")
                    image.thumbnail((640, 960), Image.Resampling.LANCZOS)
                    image.save(thumb, quality=84)
            else:
                # Graphic: produce a portrait thumbnail from the generated image.
                with Image.open(path) as image:
                    image = image.convert("RGB")
                    image.thumbnail((640, 960), Image.Resampling.LANCZOS)
                    image.save(thumb, quality=84)
        except Exception:
            return
    if thumb.exists():
        asset["thumb_path"] = store.relative_path(thumb)


def refresh_asset(asset: dict[str, Any]) -> dict[str, Any]:
    """Validate metadata (dimensions/duration) from the local file when present."""
    path = store.resolve_asset_path(asset)
    if not path:
        return asset
    if asset.get("kind") == "graphic" or asset.get("kind") == "image":
        try:
            with Image.open(path) as image:
                asset["width"], asset["height"] = image.size
        except Exception:
            pass
    elif asset.get("kind") == "video":
        try:
            info = probe(path)
            asset["width"], asset["height"] = info["width"], info["height"]
            asset["duration"] = info["duration"]
        except Exception:
            pass
    return asset


def asset_file(asset_id: str, thumb: bool = False) -> tuple[Path, str]:
    asset = store.get_asset(asset_id)
    if not asset:
        raise FileNotFoundError(f"Asset not found: {asset_id}")
    path = store.resolve_asset_path(asset)
    if not path or not path.exists():
        raise FileNotFoundError(f"Asset file not downloaded: {asset_id}")
    if thumb:
        thumb_path = asset.get("thumb_path")
        if thumb_path:
            thumb_file = config.BASE / thumb_path
            if thumb_file.exists():
                return thumb_file, "image/jpeg"
        if asset.get("kind") in {"image", "graphic"}:
            return path, "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    media_type = "video/mp4" if asset.get("kind") == "video" else (
        "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    )
    return path, media_type
