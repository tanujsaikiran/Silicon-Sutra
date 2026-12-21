"""Project, settings, log and media-index persistence for the studio."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import threading
from pathlib import Path
from typing import Any, Callable

import config
from studio.util import atomic_write_json, now_iso, read_json, safe_json

_PROJECT_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_MEDIA_LOCK = threading.RLock()

DEFAULT_SETTINGS: dict[str, Any] = {
    "default_format": "reel",
    "default_tone": "authoritative",
    "target_duration": 55,
    "voice_mode": config.VOICE_MODE,
    "tts_speed": config.TTS_SPEED,
    "music_bed": config.MUSIC_BED,
    "transition": config.STUDIO_TRANSITION,
    "visual_min_score": config.VISUAL_MIN_SCORE,
    "visual_rerank": config.VISUAL_RERANK,
    "auto_approve": config.STUDIO_AUTO_APPROVE,
    "intro": config.STUDIO_INTRO,
    "outro": config.STUDIO_OUTRO,
    "provider_order": list(config.STOCK_SOURCES),
    "render_crf": config.STUDIO_CRF,
    "render_preset": config.STUDIO_PRESET,
    "target_lufs": float(config.TARGET_LUFS) if str(config.TARGET_LUFS).replace(".", "", 1).replace("-", "", 1).isdigit() else -14.0,
    "visual_max_alternatives": config.VISUAL_MAX_ALTERNATIVES,
}


def _lock_for(project_id: str) -> threading.RLock:
    with _LOCKS_GUARD:
        lock = _PROJECT_LOCKS.get(project_id)
        if lock is None:
            lock = threading.RLock()
            _PROJECT_LOCKS[project_id] = lock
        return lock


def project_dir(project_id: str) -> Path:
    if not project_id or "/" in project_id or ".." in project_id:
        raise ValueError("Invalid project id")
    return config.PROJECTS / project_id


def project_path(project_id: str) -> Path:
    return project_dir(project_id) / "project.json"


def new_project_id() -> str:
    return "p_" + secrets.token_hex(4)


def create_project(
    topic: str,
    fmt: str = "reel",
    tone: str = "authoritative",
    target_duration: int = 55,
    sources: list[str] | None = None,
    instructions: str = "",
    request_mode: str = "topic",
    search_request: str = "",
    video_pack: str = "single",
    batch_root_id: str | None = None,
) -> dict[str, Any]:
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("A topic or search request is required")
    if fmt not in {"reel", "short", "long"}:
        fmt = "reel"
    mode = "search" if str(request_mode).strip().lower() == "search" else "topic"
    raw_search = (search_request or (topic if mode == "search" else "")).strip()
    project_id = new_project_id()
    folder = project_dir(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "audio").mkdir(exist_ok=True)
    (folder / "render" / "parts").mkdir(parents=True, exist_ok=True)
    project: dict[str, Any] = {
        "id": project_id,
        "topic": topic,
        "request_mode": mode,
        "search_request": raw_search,
        "search_resolved": False if mode == "search" else True,
        "format": fmt,
        "video_pack": video_pack,
        "batch_root_id": batch_root_id,
        "batch_projects": [],
        "tone": tone or "authoritative",
        "target_duration": max(20, min(90 if fmt != "long" else 600, int(target_duration or 55))),
        "instructions": instructions.strip(),
        "sources_input": [s.strip() for s in (sources or []) if str(s).strip()],
        "status": "draft",
        "stage": "draft",
        "progress": 0,
        "stage_message": "Ready to research",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "research": None,
        "script": None,
        "audit": None,
        "scenes": [],
        "voice": {
            "engine": "xtts",
            "identity": "Myyownvoice",
            "mode": load_settings()["voice_mode"],
            "speed": load_settings()["tts_speed"],
        },
        "timeline": None,
        "render": None,
        "qa": None,
        "approval": {"approved": False, "approved_at": None},
        "error": None,
    }
    save_project(project)
    log(project_id, "project", f"Created project: {topic}", data={"format": fmt})
    return project


def load_project(project_id: str) -> dict[str, Any]:
    path = project_path(project_id)
    if not path.exists():
        raise FileNotFoundError(f"Project not found: {project_id}")
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"Project file is invalid: {path}")
    return data


def save_project(project: dict[str, Any]) -> dict[str, Any]:
    project_id = str(project.get("id") or "")
    if not project_id:
        raise ValueError("Project has no id")
    with _lock_for(project_id):
        project["updated_at"] = now_iso()
        atomic_write_json(project_path(project_id), project)
    return project


def update_project(project_id: str, mutator: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
    """Load, mutate and save a project under a per-project lock."""
    with _lock_for(project_id):
        project = load_project(project_id)
        result = mutator(project)
        if isinstance(result, dict):
            project = result
        project["updated_at"] = now_iso()
        atomic_write_json(project_path(project_id), project)
        return project


def set_stage(
    project_id: str,
    stage: str,
    progress: int | None = None,
    message: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    def mutate(project: dict[str, Any]) -> None:
        project["stage"] = stage
        if progress is not None:
            project["progress"] = max(0, min(100, int(progress)))
        if message is not None:
            project["stage_message"] = message
        if status is not None:
            project["status"] = status

    return update_project(project_id, mutate)


def list_projects(limit: int = 100) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    for folder in config.PROJECTS.glob("p_*"):
        data = read_json(folder / "project.json")
        if not isinstance(data, dict):
            continue
        render = data.get("render") or {}
        qa = data.get("qa") or {}
        projects.append(
            {
                "id": data.get("id"),
                "topic": data.get("topic"),
                "title": (data.get("script") or {}).get("title") or data.get("topic"),
                "format": data.get("format"),
                "status": data.get("status"),
                "stage": data.get("stage"),
                "progress": data.get("progress", 0),
                "stage_message": data.get("stage_message"),
                "created_at": data.get("created_at"),
                "updated_at": data.get("updated_at"),
                "thumbnail": render.get("thumbnail_url"),
                "video_url": render.get("video_url"),
                "duration": render.get("duration"),
                "qa_status": qa.get("status"),
                "qa_score": qa.get("score"),
                "scene_count": len(data.get("scenes") or []),
                "error": data.get("error"),
            }
        )
    projects.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return projects[:limit]


def delete_project(project_id: str) -> None:
    folder = project_dir(project_id)
    if folder.exists():
        shutil.rmtree(folder)
    with _LOCKS_GUARD:
        _PROJECT_LOCKS.pop(project_id, None)


# --- Logs ---------------------------------------------------------------------


def log(
    project_id: str,
    stage: str,
    message: str,
    level: str = "info",
    data: Any = None,
) -> None:
    folder = project_dir(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": now_iso(),
        "stage": stage,
        "level": level,
        "message": message,
    }
    if data is not None:
        entry["data"] = data
    with _lock_for(project_id):
        with (folder / "logs.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(safe_json(entry) + "\n")


def read_logs(project_id: str, limit: int = 200) -> list[dict[str, Any]]:
    path = project_dir(project_id) / "logs.jsonl"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    entries: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


# --- Settings -----------------------------------------------------------------


def load_settings() -> dict[str, Any]:
    stored = read_json(config.STUDIO_SETTINGS, {})
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in DEFAULT_SETTINGS:
                settings[key] = value
    return settings


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    settings = load_settings()
    for key, value in (patch or {}).items():
        if key in DEFAULT_SETTINGS:
            settings[key] = value
    atomic_write_json(config.STUDIO_SETTINGS, settings)
    return settings


# --- Media index --------------------------------------------------------------


def load_media_index() -> dict[str, Any]:
    data = read_json(config.STUDIO_MEDIA_INDEX, {})
    return data if isinstance(data, dict) else {}


def save_media_index(index: dict[str, Any]) -> None:
    atomic_write_json(config.STUDIO_MEDIA_INDEX, index)


def upsert_asset(asset: dict[str, Any]) -> dict[str, Any]:
    asset_id = str(asset.get("asset_id") or "")
    if not asset_id:
        return asset
    with _MEDIA_LOCK:
        index = load_media_index()
        existing = index.get(asset_id) or {}
        merged = {**existing, **asset, "updated_at": now_iso()}
        if existing.get("first_seen"):
            merged["first_seen"] = existing["first_seen"]
        else:
            merged["first_seen"] = merged["updated_at"]
        index[asset_id] = merged
        save_media_index(index)
        return merged


def get_asset(asset_id: str) -> dict[str, Any] | None:
    with _MEDIA_LOCK:
        return load_media_index().get(asset_id)


def media_library() -> list[dict[str, Any]]:
    index = load_media_index()
    assets = list(index.values())
    assets.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return assets


def media_stats() -> dict[str, Any]:
    index = load_media_index()
    downloaded = sum(1 for asset in index.values() if asset.get("local_path"))
    videos = sum(1 for asset in index.values() if asset.get("kind") == "video")
    images = sum(1 for asset in index.values() if asset.get("kind") == "image")
    graphics = sum(1 for asset in index.values() if asset.get("kind") == "graphic")
    size = 0
    for asset in index.values():
        local = asset.get("local_path")
        if local:
            path = Path(local)
            if not path.is_absolute():
                path = config.BASE / path
            try:
                size += path.stat().st_size
            except OSError:
                pass
    return {
        "total": len(index),
        "downloaded": downloaded,
        "videos": videos,
        "images": images,
        "graphics": graphics,
        "bytes": size,
    }


def resolve_asset_path(asset: dict[str, Any]) -> Path | None:
    local = asset.get("local_path")
    if not local:
        return None
    path = Path(local)
    if not path.is_absolute():
        path = config.BASE / path
    return path if path.exists() else None


def project_file(project_id: str, rel: str | Path | None) -> Path | None:
    """Resolve a file stored relative to the project folder (or, for older
    records, relative to the repository root)."""
    if not rel:
        return None
    raw = Path(str(rel))
    if raw.is_absolute():
        return raw
    folder = project_dir(project_id)
    candidate = folder / raw
    if candidate.exists():
        return candidate
    alternate = config.BASE / raw
    if alternate.exists():
        return alternate
    return candidate


def relative_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(config.BASE.resolve()))
    except ValueError:
        return str(path.resolve())
