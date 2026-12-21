"""Shared helpers for the Silicon Sutra studio backend."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "into", "is", "it", "of", "on", "or", "that", "the", "to", "with", "this",
    "these", "those", "was", "were", "will", "has", "have", "had", "its",
    "their", "his", "her", "our", "your", "but", "not", "no", "than", "then",
    "so", "if", "while", "about", "after", "before", "over", "under", "more",
    "most", "some", "such", "can", "could", "would", "should", "may", "might",
    "just", "also", "very", "how", "why", "what", "when", "where", "who",
    "which", "there", "here", "been", "being", "does", "did", "doing", "new",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def timestamp() -> float:
    return time.time()


def digest(value: str, length: int = 20) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def safe_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {token for token in tokens if len(token) >= 3 and token not in STOPWORDS}


def token_list(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(token) >= 3]


def word_count(text: str) -> int:
    return len(str(text or "").split())


def slug(text: str, limit: int = 60) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (cleaned[:limit].rstrip("-") or "untitled")


def run(command: list[str], timeout: int = 600) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(
            f"Command failed ({command[0]}): {' '.join(command[:4])}...\n"
            f"{result.stderr[-1800:]}"
        )
    return result.stdout


def probe(path: Path) -> dict[str, Any]:
    """Return normalised ffprobe metadata for a media file."""
    raw = run(
        [
            "ffprobe", "-v", "error", "-show_format", "-show_streams",
            "-of", "json", str(path),
        ],
        timeout=60,
    )
    data = json.loads(raw)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    duration = 0.0
    try:
        duration = float(fmt.get("duration") or (video or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "duration": duration,
        "size": int(fmt.get("size") or 0),
        "bit_rate": int(fmt.get("bit_rate") or 0),
        "video": video,
        "audio": audio,
        "width": int((video or {}).get("width") or 0),
        "height": int((video or {}).get("height") or 0),
        "fps": _fps((video or {}).get("r_frame_rate")),
    }


def _fps(value: Any) -> float:
    try:
        text = str(value or "0/1")
        num, den = text.split("/")
        return round(float(num) / max(1.0, float(den)), 3)
    except (ValueError, ZeroDivisionError):
        return 0.0


def media_duration(path: Path) -> float:
    return float(probe(path)["duration"])


def aspect_label(width: int, height: int) -> str:
    if not width or not height:
        return "unknown"
    ratio = width / height
    if ratio < 0.7:
        return "portrait"
    if ratio > 1.3:
        return "landscape"
    return "square"


def unique(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        key = str(item).strip().lower()
        if key and key not in seen:
            seen.add(key)
            output.append(str(item).strip())
    return output


def parse_json_loose(text: str) -> Any:
    """Parse JSON from a model response, tolerating fences and prose wrappers."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    start = text.find("[")
    end = text.rfind("]")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("Response did not contain JSON")


def human_time(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60}:{seconds % 60:02d}"
