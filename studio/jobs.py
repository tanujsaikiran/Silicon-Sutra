"""Background job manager and production workflows.

Long operations run on worker threads. Heavy CPU work (voice, render, QA
regeneration) is serialised behind one lock; polling happens through
GET /api/jobs/{id} and GET /api/projects/{id}.
"""

from __future__ import annotations

import copy
import json
import re
import secrets
import shutil
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import config
import voice as voice_module
from studio import editorial, qa, render_engine, store, visuals
from studio.util import now_iso, slug, word_count

_HEAVY_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_MAX_JOBS = 120

VISUAL_ISSUE_CODES = {
    "visual_missing",
    "visual_not_downloaded",
    "visual_duplicate",
    "visual_irrelevant",
    "visual_low_relevance",
    "visual_low_resolution",
    "visual_soft_resolution",
    "visual_fallback_graphic",
    "ai_visual_as_real",
    "ai_generated_stock",
    "missing_attribution",
}


# --- Job registry --------------------------------------------------------------


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if not key.startswith("_")}


def _update(job_id: str, **fields: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(fields)
            job["updated_at"] = time.time()


def submit_job(
    project_id: str,
    kind: str,
    fn: Callable[[Callable[[int, str], None]], Any],
    *,
    heavy: bool = False,
    message: str = "Queued",
) -> dict[str, Any]:
    job_id = "j_" + secrets.token_hex(5)
    job: dict[str, Any] = {
        "id": job_id,
        "project_id": project_id,
        "kind": kind,
        "status": "queued",
        "message": message,
        "progress": 0,
        "created_at": time.time(),
        "started_at": None,
        "finished_at": None,
        "updated_at": time.time(),
        "error": None,
        "result": None,
        "_heavy": heavy,
        "_done": threading.Event(),
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
        if len(_JOBS) > _MAX_JOBS:
            finished = sorted(
                (item for item in _JOBS.values() if item["status"] in {"done", "failed"}),
                key=lambda item: item.get("finished_at") or 0,
            )
            for stale in finished[: max(0, len(_JOBS) - _MAX_JOBS)]:
                _JOBS.pop(stale["id"], None)

    def progress(pct: int, text: str = "") -> None:
        _update(job_id, progress=max(0, min(100, int(pct))), **({"message": text} if text else {}))

    def worker() -> None:
        _update(job_id, status="queued")
        lock = _HEAVY_LOCK if heavy else None
        started = False
        try:
            if lock is not None and not lock.acquire(blocking=False):
                _update(job_id, status="queued", message="Waiting for the active render/voice job to finish")
                lock.acquire()
            started = True
            _update(job_id, status="running", started_at=time.time(), message=message, progress=max(1, job["progress"]))
            result = fn(progress)
            _update(
                job_id,
                status="done",
                progress=100,
                result=result,
                finished_at=time.time(),
                message="Completed",
            )
        except Exception as exc:  # noqa: BLE001 - jobs must surface all failures
            detail = str(exc) or exc.__class__.__name__
            _update(
                job_id,
                status="failed",
                error=detail,
                finished_at=time.time(),
                message=detail[:300],
            )
            if project_id:
                try:
                    store.log(project_id, kind, f"Job failed: {detail}", "error")
                    store.update_project(
                        project_id,
                        lambda item: item.update(
                            {
                                "status": "failed",
                                "stage": kind,
                                "error": detail[:400],
                                "stage_message": detail[:220],
                            }
                        ),
                    )
                except Exception:
                    pass
        finally:
            if lock is not None and started:
                lock.release()
            with _JOBS_LOCK:
                stored = _JOBS.get(job_id)
                if stored is not None:
                    stored["_done"].set()

    thread = threading.Thread(target=worker, name=f"job-{kind}-{job_id}", daemon=True)
    job["_thread"] = thread
    thread.start()
    return _public_job(job)


def get_job(job_id: str) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return _public_job(job) if job else None


def wait_job(job_id: str, timeout: float = 120.0) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        return None
    job["_done"].wait(timeout)
    return get_job(job_id)


def list_jobs(project_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    with _JOBS_LOCK:
        jobs = [_public_job(job) for job in _JOBS.values() if project_id is None or job["project_id"] == project_id]
    jobs.sort(key=lambda item: item["created_at"], reverse=True)
    return jobs[:limit]


# --- Timeline helpers ----------------------------------------------------------


def _scene_duration(scene: dict[str, Any], fps: int) -> tuple[float, bool]:
    voice = scene.get("voice") or {}
    try:
        voice_duration = float(voice.get("duration") or 0.0)
    except (TypeError, ValueError):
        voice_duration = 0.0
    if voice_duration > 0:
        return round((voice_duration + 0.42) * fps) / fps, True
    estimate = max(1.8, word_count(scene.get("narration", "")) / 2.55 + 0.35)
    return round(estimate * fps) / fps, False


def build_timeline(project: dict[str, Any]) -> dict[str, Any]:
    fps = int(config.STUDIO_FPS)
    portrait = project.get("format") != "long"
    width, height = (config.STUDIO_WIDTH, config.STUDIO_HEIGHT) if portrait else (1920, 1080)
    settings = store.load_settings()
    transition = str(settings.get("transition") or config.STUDIO_TRANSITION)
    transition_seconds = render_engine.TRANSITION_SECONDS.get(transition, 0.28)
    scenes = project.get("scenes") or []

    sequence: list[dict[str, Any]] = []
    if settings.get("intro", config.STUDIO_INTRO):
        sequence.append({"kind": "intro", "scene_id": None, "duration": render_engine.INTRO_SECONDS, "voiced": True})
    for scene in scenes:
        duration, voiced = _scene_duration(scene, fps)
        sequence.append(
            {
                "kind": "scene",
                "scene_id": scene.get("scene_id"),
                "duration": duration,
                "voiced": voiced,
                "label": scene.get("caption") or scene.get("narration", "")[:40],
                "transition": scene.get("transition"),
            }
        )
    if settings.get("outro", config.STUDIO_OUTRO):
        sequence.append({"kind": "outro", "scene_id": None, "duration": render_engine.OUTRO_SECONDS, "voiced": True})

    if not sequence:
        return {
            "fps": fps, "width": width, "height": height, "portrait": portrait,
            "intro": None, "outro": None, "scenes": [],
            "total_duration": 0.0, "transition": transition,
            "transition_seconds": transition_seconds, "tracks": {"video": [], "audio": []},
        }

    transitions = render_engine.transition_plan(sequence, transition)
    total_transition_seconds = sum(float(item["duration"]) for item in transitions)
    total_duration = round(sum(item["duration"] for item in sequence) - total_transition_seconds, 3)
    cursor = 0.0
    timeline_scenes: list[dict[str, Any]] = []
    video_track: list[dict[str, Any]] = []
    audio_track: list[dict[str, Any]] = []
    intro_meta = None
    outro_meta = None
    scene_by_id = {scene.get("scene_id"): scene for scene in scenes}
    for position, item in enumerate(sequence):
        join = transitions[position - 1] if position else {"type": "none", "duration": 0.0}
        join_duration = float(join["duration"])
        start = max(0.0, cursor - join_duration) if position else 0.0
        end = start + item["duration"]
        entry = {
            "kind": item["kind"],
            "scene_id": item.get("scene_id"),
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(item["duration"], 3),
            "label": item.get("label") or item["kind"].title(),
            "voiced": item.get("voiced", True),
            "transition_in": join["type"],
        }
        if item["kind"] == "intro":
            intro_meta = entry
        elif item["kind"] == "outro":
            outro_meta = entry
        else:
            label = entry["label"]
            meta = {
                "scene_id": item["scene_id"],
                "kind": "scene",
                "start": entry["start"],
                "end": entry["end"],
                "duration": entry["duration"],
                "voiced": entry["voiced"],
                "caption": label,
            }
            timeline_scenes.append(meta)
            scene = scene_by_id.get(item["scene_id"]) or {}
            audio_track.append(
                {
                    "scene_id": item["scene_id"],
                    "start": entry["start"],
                    "end": entry["end"],
                    "duration": entry["duration"],
                    "kind": "voice",
                    "label": label,
                    "voiced": entry["voiced"],
                    "engine": (scene.get("voice") or {}).get("engine"),
                }
            )
        video_track.append(entry)
        cursor = start + item["duration"]

    return {
        "fps": fps,
        "width": width,
        "height": height,
        "portrait": portrait,
        "intro": intro_meta,
        "outro": outro_meta,
        "scenes": timeline_scenes,
        "total_duration": total_duration,
        "transition": transition,
        "transition_seconds": transition_seconds,
        "transitions": transitions,
        "tracks": {"video": video_track, "audio": audio_track},
        "estimated": not all(scene.get("voice") for scene in scenes),
    }


def refresh_timeline(project_id: str, status: str | None = None) -> dict[str, Any]:
    project = store.load_project(project_id)
    timeline = build_timeline(project)

    def mutate(item: dict[str, Any]) -> None:
        item["timeline"] = timeline
        if status:
            item["status"] = status

    store.update_project(project_id, mutate)
    return timeline


# --- Editorial jobs --------------------------------------------------------------


def research_job(project_id: str, force: bool = False, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    project = store.load_project(project_id)

    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    report(10, "Collecting sources")
    store.set_stage(project_id, "research", 10, "Collecting sources", status="researching")
    research = editorial.research_topic(project, force=force)
    report(100, "Research ready")
    return {"key_facts": len(research.get("key_facts") or []), "sources": len(research.get("sources") or []), "quality": research.get("quality")}


def script_job(
    project_id: str,
    instructions: str = "",
    force: bool = False,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    if not project.get("research"):
        report(5, "Researching topic")
        editorial.research_topic(project)
        project = store.load_project(project_id)
    report(30, "Writing script and visual plan")
    script = editorial.generate_script(project, instructions=instructions, force=force)
    report(80, "Fact-checking script")
    try:
        editorial.audit_script(store.load_project(project_id))
    except Exception as exc:  # noqa: BLE001 - audit is best-effort
        store.log(project_id, "audit", f"Fact audit skipped: {exc}", "warn")
    report(100, "Script ready")
    return {"title": script.get("title"), "scenes": len(store.load_project(project_id).get("scenes") or [])}


def audit_job(project_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    if progress:
        progress(25, "Fact-checking the script")
    audit = editorial.audit_script(store.load_project(project_id))
    if progress:
        progress(100, f"Fact audit: {audit.get('overall')}")
    return audit


def regenerate_script_scene_job(
    project_id: str,
    scene_id: str,
    instructions: str = "",
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    if progress:
        progress(20, f"Rewriting {scene_id}")
    scene = editorial.regenerate_scene(store.load_project(project_id), scene_id, instructions=instructions)
    try:
        editorial.audit_script(store.load_project(project_id))
    except Exception as exc:  # noqa: BLE001
        store.log(project_id, "audit", f"Fact audit skipped: {exc}", "warn")
    store.update_project(project_id, lambda item: item.update({"approval": {"approved": False, "approved_at": None}}))
    if progress:
        progress(100, f"{scene_id} rewritten")
    return {"scene_id": scene_id, "caption": scene.get("caption")}


# --- Visual jobs -----------------------------------------------------------------


def _search_one(project: dict[str, Any], scene_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    project = store.load_project(project["id"])
    scene = next((item for item in project.get("scenes") or [] if item.get("scene_id") == scene_id), None)
    if scene is None:
        raise ValueError(f"Scene not found: {scene_id}")
    used_ids, used_tags = visuals.used_context(project, exclude_scene_id=scene_id)
    if progress:
        progress(20, f"Searching visuals for {scene_id}")
    result = visuals.search_scene(project, scene, used_ids, used_tags, store_result=True)
    store.update_project(
        project["id"],
        lambda item: item.update(
            {
                "status": "storyboard_ready",
                "approval": {"approved": False, "approved_at": None},
                "error": None,
            }
        ),
    )
    selected = result.get("selected") or {}
    store.set_stage(project["id"], "visuals", 100, f"Visuals ready for {scene_id}", status="storyboard_ready")
    if progress:
        progress(100, f"{scene_id} visual ready")
    return {
        "scene_id": scene_id,
        "asset_id": selected.get("asset_id"),
        "provider": selected.get("provider"),
        "score": (selected.get("score") or {}).get("total"),
        "candidates": result.get("candidate_count", 0),
    }


def search_scene_job(project_id: str, scene_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    return _search_one(store.load_project(project_id), scene_id, progress)


def search_all_job(project_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before searching visuals")
    report(5, "Searching visuals for all scenes")
    visuals.search_all(project)
    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "approval": {"approved": False, "approved_at": None},
                "status": "storyboard_ready",
                "error": None,
            }
        ),
    )
    report(100, "Storyboard ready for review")
    return {"scenes": len(scenes)}


def select_asset_job(project_id: str, scene_id: str, asset_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    if progress:
        progress(15, "Downloading selected asset")
    chosen = visuals.select_asset(store.load_project(project_id), scene_id, asset_id)
    store.update_project(project_id, lambda item: item.update({"approval": {"approved": False, "approved_at": None}}))
    store.set_stage(project_id, "visuals", 100, f"{scene_id}: manual visual selected", status="storyboard_ready")
    if progress:
        progress(100, "Visual selected")
    return {"scene_id": scene_id, "asset_id": chosen.get("asset_id"), "provider": chosen.get("provider")}


# --- Voice / timeline jobs -------------------------------------------------------


def voice_job(
    project_id: str,
    scene_ids: list[str] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before synthesizing voice")
    targets = set(scene_ids) if scene_ids else None
    missing = targets - {scene.get("scene_id") for scene in scenes} if targets else set()
    if missing:
        raise ValueError(f"Unknown scene id(s): {', '.join(sorted(missing))}")
    voice_settings = project.get("voice") or {}
    settings = store.load_settings()
    mode = str(voice_settings.get("mode") or settings.get("voice_mode") or config.VOICE_MODE)
    speed = float(voice_settings.get("speed") or settings.get("tts_speed") or config.TTS_SPEED)
    project_dir = store.project_dir(project_id)
    (project_dir / "audio").mkdir(parents=True, exist_ok=True)
    store.set_stage(project_id, "voice", 4, "Preparing narration", status="voicing")
    report(4, "Preparing narration")

    selected = [scene for scene in scenes if targets is None or scene.get("scene_id") in targets]
    total = len(selected)
    for index, scene in enumerate(selected):
        scene_id = scene["scene_id"]
        narration = str(scene.get("narration") or "").strip()
        if not narration:
            raise ValueError(f"{scene_id}: narration is empty")
        report(int(6 + 80 * index / max(1, total)), f"Synthesizing {scene_id} ({index + 1}/{total})")
        store.log(project_id, "voice", f"{scene_id}: synthesizing {word_count(narration)} words (mode={mode}, speed={speed})")
        audio_path = project_dir / "audio" / f"{scene_id}.wav"
        result = voice_module.synth_scene(narration, audio_path, mode=mode, speed=speed)
        words = [
            {"start": round(float(item.start), 4), "end": round(float(item.end), 4), "word": str(item.word)}
            for item in result.words
        ]
        scene_voice = {
            "path": store.relative_path(audio_path),
            "duration": round(float(result.duration), 3),
            "engine": result.engine,
            "words": words,
            "mode": mode,
            "speed": speed,
        }

        def mutate(item: dict[str, Any], sid: str = scene_id, data: dict[str, Any] = scene_voice) -> None:
            for existing in item.get("scenes") or []:
                if existing.get("scene_id") == sid:
                    existing["voice"] = data
                    existing["render"] = None
                    existing["qa"] = {"status": "pending", "issues": []}
                    break
            # Storyboard approval stays valid: visuals did not change, and the
            # render gate still requires that approval before any render runs.
            item["render"] = None
            item["qa"] = None

        store.update_project(project_id, mutate)

    report(92, "Building timeline")
    timeline = refresh_timeline(project_id, status="timeline_ready")
    store.set_stage(project_id, "timeline", 100, "Timeline ready for render", status="timeline_ready")
    report(100, "Voice and timeline ready")
    engines = sorted({(scene.get("voice") or {}).get("engine") for scene in store.load_project(project_id).get("scenes") or [] if scene.get("voice")})
    return {
        "scenes": total,
        "total_duration": timeline.get("total_duration"),
        "engine": engines[0] if len(engines) == 1 else engines,
    }


def voice_preview(project_id: str, text: str, mode: str | None = None, speed: float | None = None) -> dict[str, Any]:
    project = store.load_project(project_id)
    voice_settings = project.get("voice") or {}
    settings = store.load_settings()
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()[:260]
    if not cleaned:
        raise ValueError("Preview text is empty")
    mode = (mode or str(voice_settings.get("mode") or settings.get("voice_mode") or config.VOICE_MODE)).strip().lower()
    speed = float(speed if speed is not None else (voice_settings.get("speed") or settings.get("tts_speed") or config.TTS_SPEED))
    speed = max(0.7, min(1.3, speed))
    project_dir = store.project_dir(project_id)
    destination = project_dir / "audio" / "preview.wav"
    store.log(project_id, "voice", f"Voice preview ({len(cleaned.split())} words, mode={mode}, speed={speed})")
    result = voice_module.synth_scene(cleaned, destination, mode=mode, speed=speed)
    return {
        "url": f"/api/projects/{project_id}/audio/preview.wav?t={int(time.time())}",
        "duration": round(float(result.duration), 3),
        "engine": result.engine,
        "mode": mode,
        "speed": speed,
        "text": cleaned,
    }


def voices_info() -> dict[str, Any]:
    references = []
    for path in sorted(config.VOICES_DIR.glob("*")):
        if path.suffix.lower() in {".mp3", ".wav", ".m4a", ".flac"} and path.is_file():
            references.append(
                {
                    "name": path.name,
                    "size": path.stat().st_size,
                    "primary": path.name == "Myyownvoice.mp3",
                    "prepared": (config.VOICES_DIR / "ref_Myyownvoice_clean.wav").exists(),
                }
            )
    return {
        "identity": "Myyownvoice",
        "locked": True,
        "engine": "xtts",
        "mode": config.VOICE_MODE,
        "speed": config.TTS_SPEED,
        "modes": [
            {"id": "clone", "label": "Voice clone", "detail": "Locked XTTS clone of the personal reference"},
            {"id": "blend", "label": "Clone · blend", "detail": "Same locked reference, alternate engine mode"},
        ],
        "timing": "faster-whisper word timestamps (estimated fallback)",
        "references": references,
    }


# --- Render / QA jobs ------------------------------------------------------------


def _ensure_visuals(project: dict[str, Any], progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    """Make sure every scene has a downloaded selectable visual before render."""
    project = store.load_project(project["id"])
    scenes = project.get("scenes") or []
    changed = False
    for index, scene in enumerate(scenes):
        selected = (scene.get("visual") or {}).get("selected")
        needs = True
        if isinstance(selected, dict) and selected.get("asset_id"):
            local = store.resolve_asset_path(selected)
            if local is not None:
                needs = False
            else:
                try:
                    path = visuals.ensure_local(selected)
                except Exception as exc:  # noqa: BLE001
                    store.log(project["id"], "visuals", f"{scene.get('scene_id')}: re-download failed: {exc}", "warn")
                    path = None
                if path is not None:
                    selected["local_path"] = store.relative_path(path)
                    store.upsert_asset(selected)
                    needs = False
        if needs:
            if progress:
                progress(5, f"Finding a visual for {scene.get('scene_id')}")
            used_ids, used_tags = visuals.used_context(project, exclude_scene_id=scene.get("scene_id"))
            visuals.search_scene(project, scene, used_ids, used_tags, store_result=True)
            changed = True
    if changed:
        project = store.load_project(project["id"])
    return project


def render_job(
    project_id: str,
    scene_ids: list[str] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before rendering")
    if scene_ids:
        known = {scene.get("scene_id") for scene in scenes}
        unknown = [sid for sid in scene_ids if sid not in known]
        if unknown:
            raise ValueError(f"Unknown scene id(s): {', '.join(unknown)}")
    report(2, "Preparing visuals")
    project = _ensure_visuals(project, progress)
    if not project.get("timeline"):
        refresh_timeline(project_id)
    if not scene_ids:
        # Fresh full render: every scene is rebuilt.
        scene_ids = None

    def render_progress(pct: int, text: str) -> None:
        report(int(4 + 86 * max(0, min(100, pct)) / 100), text)

    render_meta = render_engine.render_project(
        project,
        only_scene_ids=scene_ids,
        progress=render_progress,
    )
    report(92, "Running quality gate")
    fresh = store.load_project(project_id)
    summary = qa.run_qa(fresh, progress=lambda pct, text: report(92 + int(8 * pct / 100), text))
    report(100, f"Render complete · QA {summary['status']}")
    return {
        "render": {
            "duration": render_meta.get("duration"),
            "width": render_meta.get("width"),
            "height": render_meta.get("height"),
            "fps": render_meta.get("fps"),
            "size": render_meta.get("size"),
        },
        "qa": {"status": summary["status"], "score": summary["score"], "failed_scenes": summary["failed_scenes"]},
    }


def qa_job(project_id: str, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    summary = qa.run_qa(store.load_project(project_id), progress=progress)
    return {"status": summary["status"], "score": summary["score"], "failed_scenes": summary["failed_scenes"]}


def qa_regenerate_job(
    project_id: str,
    scene_ids: list[str] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    report(4, "Reading QA report")
    previous = project.get("qa") or qa.run_qa(project)
    project = store.load_project(project_id)
    scenes = project.get("scenes") or []
    known = {scene.get("scene_id") for scene in scenes}
    if scene_ids:
        targets = [sid for sid in scene_ids if sid in known]
    else:
        targets = list(previous.get("failed_scenes") or [])
    if not targets:
        blocking_global = [
            issue for issue in previous.get("issues") or []
            if issue.get("severity") == "fail" and not issue.get("scene_id")
        ]
        if not blocking_global:
            report(100, "Nothing to regenerate")
            return {"regenerated_scenes": [], "qa": {"status": previous.get("status"), "score": previous.get("score")}}
        # Global-only failure (for example black frames in the assembled file): rebuild everything.
        report(15, "Rebuilding full timeline for global issues")
        outcome = render_job(project_id, None, progress=lambda pct, text: report(15 + int(pct * 0.85), text))
        return {"regenerated_scenes": [scene.get("scene_id") for scene in scenes], **outcome}

    # 1. Re-search visuals for scenes whose blocking issues are visual.
    refreshed: list[str] = []
    for index, scene_id in enumerate(targets):
        project = store.load_project(project_id)
        scene = next((item for item in project.get("scenes") or [] if item.get("scene_id") == scene_id), None)
        if scene is None:
            continue
        scene_issues = (previous.get("scenes") or {}).get(scene_id, {}).get("issues") or []
        codes = {issue.get("code") for issue in scene_issues if issue.get("severity") == "fail"}
        if codes & VISUAL_ISSUE_CODES:
            report(6 + int(22 * index / max(1, len(targets))), f"Re-searching visual for {scene_id}")
            used_ids, used_tags = visuals.used_context(project, exclude_scene_id=scene_id)
            visuals.search_scene(project, scene, used_ids, used_tags, store_result=True)
            refreshed.append(scene_id)

    # 2. Re-render only the affected scene parts and reassemble.
    report(30, f"Re-rendering {len(targets)} scene(s)")
    project = store.load_project(project_id)
    project = _ensure_visuals(project)
    render_meta = render_engine.render_project(
        project,
        only_scene_ids=targets,
        progress=lambda pct, text: report(30 + int(55 * max(0, min(100, pct)) / 100), text),
    )
    report(88, "Re-running quality gate")
    summary = qa.run_qa(
        store.load_project(project_id),
        progress=lambda pct, text: report(88 + int(12 * pct / 100), text),
    )
    store.log(project_id, "qa", f"Regenerated scenes: {', '.join(targets)} → QA {summary['status']}")
    report(100, f"QA {summary['status']}")
    return {
        "regenerated_scenes": targets,
        "visuals_refreshed": refreshed,
        "duration": render_meta.get("duration"),
        "qa": {"status": summary["status"], "score": summary["score"], "failed_scenes": summary["failed_scenes"]},
    }


# --- Export ----------------------------------------------------------------------


def export_job(
    project_id: str,
    platform: str = "instagram",
    title: str | None = None,
    caption: str | None = None,
    tags: list[str] | None = None,
    privacy: str = "private",
    upload: bool = False,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    render = project.get("render") or {}
    project_dir = store.project_dir(project_id)
    final = store.project_file(project_id, render.get("path") or "render/final.mp4")
    if not render or final is None or not final.exists():
        raise ValueError("Render the video before exporting")
    summary = project.get("qa") or {}
    if summary.get("status") == "fail":
        raise ValueError("QA has blocking issues. Regenerate the failed scenes before exporting.")
    script = project.get("script") or {}
    project_title = str(title or script.get("title") or project.get("topic") or "Silicon Sutra").strip()
    export_title = project_title[:100]
    export_slug = slug(export_title, 48)
    description = str(caption or script.get("description") or script.get("hook") or "").strip()
    tag_list = [str(tag).strip().lstrip("#") for tag in (tags if tags is not None else script.get("tags") or []) if str(tag).strip()]
    platform = (platform or "instagram").strip().lower()
    exports_dir = project_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    report(20, "Copying master video")
    video_path = exports_dir / f"{export_slug}.mp4"
    if video_path.resolve() != final.resolve():
        shutil.copy2(final, video_path)
    report(60, "Building publishing metadata")

    # Attribution + source provenance for the export.
    credits: dict[str, dict[str, Any]] = {}
    for scene in project.get("scenes") or []:
        selected = (scene.get("visual") or {}).get("selected")
        if not isinstance(selected, dict):
            continue
        asset_id = selected.get("asset_id")
        if asset_id and asset_id not in credits:
            credits[asset_id] = {
                "scene_id": scene.get("scene_id"),
                "provider": visuals.PROVIDER_LABEL.get(selected.get("provider", ""), selected.get("provider")),
                "title": selected.get("title"),
                "attribution": selected.get("attribution") or {},
            }
    sources = [
        {"id": source.get("id"), "publisher": source.get("publisher"), "title": source.get("title"), "url": source.get("url")}
        for source in (project.get("research") or {}).get("sources") or []
    ]
    aspect = "9:16" if project.get("format") != "long" else "16:9"
    platform_hint = {
        "instagram": "Instagram Reels · 1080×1920 · H.264/AAC",
        "youtube": "YouTube Shorts · 1080×1920 · H.264/AAC",
        "tiktok": "TikTok · 1080×1920 · H.264/AAC",
    }.get(platform, f"{platform} · {aspect}")
    metadata: dict[str, Any] = {
        "id": export_slug,
        "project_id": project_id,
        "title": export_title,
        "platform": platform,
        "platform_hint": platform_hint,
        "privacy": privacy if privacy in {"private", "unlisted", "public"} else "private",
        "description": description,
        "tags": tag_list,
        "hashtags": ["#" + re.sub(r"[^A-Za-z0-9_]", "", tag) for tag in tag_list if re.sub(r"[^A-Za-z0-9_]", "", tag)],
        "video": {
            "file": video_path.name,
            "width": render.get("width"),
            "height": render.get("height"),
            "fps": render.get("fps"),
            "duration": render.get("duration"),
            "size": video_path.stat().st_size,
        },
        "qa": {"status": summary.get("status"), "score": summary.get("score")},
        "creative_quality": summary.get("creative_report") or {
            "status": "not_run",
            "checks": [],
            "summary": "Creative QA has not been run for this render.",
        },
        "creative_quality_file": "creative_quality.json",
        "sources": sources,
        "credits": list(credits.values()),
        "youtube_uploaded": False,
        "youtube_video_id": None,
        "created_at": now_iso(),
    }
    store.log(project_id, "export", f"Export prepared: {video_path.name} ({platform})")
    if upload and platform == "youtube":
        report(75, "Uploading to YouTube")
        try:
            import youtube_upload

            video_id = youtube_upload.upload(
                {
                    "id": export_slug,
                    "title": export_title,
                    "description": description + ("\n\n" + " ".join(metadata["hashtags"]) if metadata["hashtags"] else ""),
                    "tags": tag_list,
                    "privacy": metadata["privacy"],
                    "kind": "short" if project.get("format") != "long" else "long",
                },
                exports_dir,
            )
            metadata["youtube_uploaded"] = bool(video_id)
            metadata["youtube_video_id"] = video_id
        except Exception as exc:  # noqa: BLE001 - surface upload failure to the UI
            raise RuntimeError(f"YouTube upload failed: {exc}") from exc
    (exports_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    (exports_dir / "creative_quality.json").write_text(
        json.dumps(metadata["creative_quality"], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    project_meta = {
        **metadata,
        "video_path": store.relative_path(video_path),
        "video_url": f"/api/projects/{project_id}/exports/{video_path.name}",
        "creative_quality_url": f"/api/projects/{project_id}/exports/creative_quality.json",
    }
    def mutate(item: dict[str, Any]) -> None:
        item["export"] = project_meta
        if (item.get("qa") or {}).get("status") != "fail":
            item["status"] = "ready"
        item["stage"] = "export"
        item["progress"] = 100
        item["stage_message"] = "Export ready for publishing"
        item["error"] = None

    store.update_project(project_id, mutate)
    report(100, "Export ready")
    return project_meta


def export_listing(project: dict[str, Any]) -> list[dict[str, Any]]:
    project_dir = store.project_dir(project["id"])
    exports_dir = project_dir / "exports"
    items: list[dict[str, Any]] = []
    if not exports_dir.exists():
        return items
    for path in sorted(exports_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
        items.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "modified": path.stat().st_mtime,
                "url": f"/api/projects/{project['id']}/exports/{path.name}",
            }
        )
    return items
