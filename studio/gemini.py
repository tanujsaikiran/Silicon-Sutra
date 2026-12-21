"""Server-side Gemini client with caching, retries and strict JSON output."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

import requests

import config
from studio import store
from studio.util import atomic_write_json, digest, parse_json_loose, read_json

CACHE_DIR = config.STUDIO_CACHE / "gemini"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
CACHE_TTL = 7 * 24 * 3600


class GeminiError(RuntimeError):
    pass


def available() -> bool:
    return bool(config.GEMINI_API_KEY)


def model_name() -> str:
    return config.GEMINI_MODEL


def masked_key() -> str:
    key = config.GEMINI_API_KEY
    if not key:
        return ""
    return "••••" + key[-4:]


def _cache_path(key: str) -> Any:
    return CACHE_DIR / f"{key}.json"


def generate_json(
    prompt: str,
    schema: dict[str, Any],
    *,
    model: str | None = None,
    temperature: float = 0.7,
    retries: int = 3,
    timeout: int = 120,
    use_cache: bool = True,
    cache_scope: str = "",
    project_id: str | None = None,
) -> dict[str, Any]:
    if not available():
        raise GeminiError("GEMINI_API_KEY is not configured on the server")
    model = model or config.GEMINI_MODEL
    key = digest(
        json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "schema": schema,
                "temperature": temperature,
                "scope": cache_scope,
            },
            sort_keys=True,
            ensure_ascii=False,
        ),
        32,
    )
    cache_file = _cache_path(key)
    if use_cache and cache_file.exists():
        cached = read_json(cache_file)
        if isinstance(cached, dict) and cached.get("result") is not None:
            if time.time() - float(cached.get("ts") or 0) < CACHE_TTL:
                return cached["result"]

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    headers = {
        "x-goog-api-key": config.GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "responseSchema": schema,
            "maxOutputTokens": 8192,
        },
    }
    last_error = "No response received"
    for attempt in range(max(1, retries)):
        started = time.time()
        try:
            response = requests.post(url, headers=headers, json=body, timeout=timeout)
            if response.status_code == 429 or response.status_code >= 500:
                detail = response.text[:400]
                raise GeminiError(f"Gemini HTTP {response.status_code}: {detail}")
            if response.status_code >= 400:
                detail = response.text[:500]
                raise GeminiError(f"Gemini HTTP {response.status_code}: {detail}")
            payload = response.json()
            feedback = payload.get("promptFeedback") or {}
            if feedback.get("blockReason"):
                raise GeminiError(f"Gemini blocked the prompt: {feedback['blockReason']}")
            candidates = payload.get("candidates") or []
            if not candidates:
                raise GeminiError("Gemini returned no candidates")
            candidate = candidates[0]
            finish = candidate.get("finishReason")
            parts = (candidate.get("content") or {}).get("parts") or []
            text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
            if not text.strip():
                raise GeminiError(f"Gemini returned an empty response (finishReason={finish})")
            result = parse_json_loose(text)
            if not isinstance(result, dict):
                raise GeminiError("Gemini response was JSON but not an object")
            usage = payload.get("usageMetadata") or {}
            if use_cache:
                atomic_write_json(
                    cache_file,
                    {
                        "ts": time.time(),
                        "model": model,
                        "usage": usage,
                        "elapsed": round(time.time() - started, 2),
                        "result": result,
                    },
                )
            if project_id:
                store.log(
                    project_id,
                    "gemini",
                    f"{model} responded in {time.time() - started:.1f}s",
                    data={"tokens": usage.get("totalTokenCount"), "cached": False},
                )
            return result
        except (requests.RequestException, ValueError, GeminiError, KeyError, IndexError) as exc:
            last_error = str(exc)
            if project_id:
                store.log(project_id, "gemini", f"Attempt {attempt + 1} failed: {last_error}", "warn")
            if attempt + 1 < retries:
                time.sleep(min(12, 2 ** (attempt + 1)))
    raise GeminiError(f"Gemini failed after {retries} attempts: {last_error}")


def generate_image(
    prompt: str,
    destination: Any,
    *,
    model: str | None = None,
    timeout: int = 180,
) -> bool:
    """Generate an image when an image-capable Gemini model is configured.

    Returns True when an image was written. Never raises for provider errors;
    the caller falls back to an original branded graphic.
    """
    model = (model or config.GEMINI_IMAGE_MODEL).strip()
    if not model or not available():
        return False
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["TEXT", "IMAGE"],
            "temperature": 0.6,
        },
    }
    try:
        response = requests.post(
            url,
            headers={
                "x-goog-api-key": config.GEMINI_API_KEY,
                "Content-Type": "application/json",
            },
            json=body,
            timeout=timeout,
        )
        if response.status_code >= 400:
            return False
        payload = response.json()
        for candidate in payload.get("candidates") or []:
            for part in (candidate.get("content") or {}).get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    import base64

                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(base64.b64decode(inline["data"]))
                    return destination.stat().st_size > 20_000
    except (requests.RequestException, ValueError, KeyError, OSError):
        return False
    return False


def config_status() -> dict[str, Any]:
    return {
        "gemini": available(),
        "gemini_model": model_name(),
        "gemini_image_model": config.GEMINI_IMAGE_MODEL or None,
        "gemini_key_hint": masked_key() or None,
        "pixabay": bool(config.PIXABAY_API_KEY),
        "pexels": bool(config.PEXELS_API_KEY),
        "youtube": (config.BASE / "client_secret.json").exists(),
        "remotion": config.REMOTION_ENABLED and (config.REMOTION_DIR / "node_modules").exists(),
    }
