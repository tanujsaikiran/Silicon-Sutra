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
_CURRENT_JOB = threading.local()


class JobCancelled(Exception):
    """Raised when a user requests that the current background job stop."""


def check_cancelled() -> None:
    job_id = getattr(_CURRENT_JOB, "id", None)
    if not job_id:
        return
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        cancel_event = job.get("_cancel") if job else None
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelled("Stopped by user")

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
        "_cancel": threading.Event(),
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
        if len(_JOBS) > _MAX_JOBS:
            finished = sorted(
                (item for item in _JOBS.values() if item["status"] in {"done", "failed", "cancelled"}),
                key=lambda item: item.get("finished_at") or 0,
            )
            for stale in finished[: max(0, len(_JOBS) - _MAX_JOBS)]:
                _JOBS.pop(stale["id"], None)

    def progress(pct: int, text: str = "") -> None:
        _update(job_id, progress=max(0, min(100, int(pct))), **({"message": text} if text else {}))

    def worker() -> None:
        _CURRENT_JOB.id = job_id
        _update(job_id, status="queued")
        lock = _HEAVY_LOCK if heavy else None
        started = False
        try:
            if lock is not None and not lock.acquire(blocking=False):
                _update(job_id, status="queued", message="Waiting for the active render/voice job to finish")
                while not lock.acquire(timeout=0.2):
                    check_cancelled()
            started = True
            check_cancelled()
            _update(job_id, status="running", started_at=time.time(), message=message, progress=max(1, job["progress"]))
            result = fn(progress)
            check_cancelled()
            _update(
                job_id,
                status="done",
                progress=100,
                result=result,
                finished_at=time.time(),
                message="Completed",
            )
        except JobCancelled:
            _update(
                job_id,
                status="cancelled",
                finished_at=time.time(),
                message="Stopped by user",
            )
            if project_id:
                store.update_project(
                    project_id,
                    lambda item: item.update(
                        {
                            "status": "stopped",
                            "stage": "stopped",
                            "stage_message": "Stopped by user",
                            "error": None,
                        }
                    ),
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
            if hasattr(_CURRENT_JOB, "id"):
                del _CURRENT_JOB.id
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


def request_stop(project_ids: set[str]) -> list[str]:
    """Request cancellation of all queued or running jobs for the projects."""
    stopped: list[str] = []
    with _JOBS_LOCK:
        for job in _JOBS.values():
            if job["project_id"] in project_ids and job["status"] in {"queued", "running"}:
                job["_cancel"].set()
                stopped.append(job["id"])
    return stopped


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


def _resolve_search_request(project_id: str, report: Callable[[int, str], None]) -> dict[str, Any]:
    project = store.load_project(project_id)
    if project.get("request_mode") != "search" or project.get("search_resolved"):
        return project
    request_text = str(project.get("search_request") or project.get("topic") or "").strip()
    report(3, "Searching trending topics online")
    store.set_stage(project_id, "research", 3, "Searching trending topics online", status="researching")
    discovery = editorial.discover_trending_topics(request_text, limit=6)
    best_topic = str(discovery.get("best_topic") or request_text).strip() or request_text
    top_urls = [
        str(item.get("url") or "").strip()
        for item in (discovery.get("candidates") or [])[:2]
        if str(item.get("url") or "").strip().startswith(("http://", "https://"))
    ]

    def mutate(item: dict[str, Any]) -> None:
        item["topic"] = best_topic
        item["search_resolved"] = True
        item["search_discovery"] = discovery
        if not item.get("sources_input") and top_urls:
            item["sources_input"] = top_urls

    store.update_project(project_id, mutate)
    store.log(project_id, "research", f"Trending search selected topic: {best_topic}", data={"request": request_text})
    return store.load_project(project_id)


def research_job(project_id: str, force: bool = False, progress: Callable[[int, str], None] | None = None) -> dict[str, Any]:
    def report(pct: int, text: str) -> None:
        if progress:
            progress(pct, text)

    project = _resolve_search_request(project_id, report)
    report(10, "Collecting sources")
    store.set_stage(project_id, "research", 10, "Collecting sources", status="researching")
    research = editorial.research_topic(project, force=force)
    report(100, "Research ready")
    return {"key_facts": len(research.get("key_facts") or []), "sources": len(research.get("sources") or []), "quality": research.get("quality"), "topic": project.get("topic")}


def auto_pipeline_job(
    project_id: str,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Run the full pipeline automatically from search/research through Render & QA.

    Does not pause for manual approval between sections. After completion, the user
    can still visit any section (Script, Storyboard, Voice, Timeline, Render) to
    adjust that stage and re-run only what changed.
    """
    def report(pct: int, text: str) -> None:
        check_cancelled()
        if progress:
            progress(max(0, min(100, int(pct))), text)

    # 1. Search / resolve trending topic if needed (0–8%)
    check_cancelled()
    project = _resolve_search_request(project_id, report)

    # 2. Research (8–18%)
    if not project.get("research"):
        report(8, "Collecting sources & building factual brief")
        store.set_stage(project_id, "research", 8, f"Researching: {project['topic']}", status="researching")
        editorial.research_topic(project)
        check_cancelled()
        project = store.load_project(project_id)

    # 3. Script + fact audit (18–32%)
    if not project.get("scenes"):
        report(18, "Writing script and scene plan")
        store.set_stage(project_id, "script", 18, "Writing script and scene plan", status="scripting")
        editorial.generate_script(project)
        check_cancelled()
        report(28, "Fact-checking script")
        try:
            editorial.audit_script(store.load_project(project_id))
            check_cancelled()
        except Exception as exc:  # noqa: BLE001 - audit is best-effort
            store.log(project_id, "audit", f"Fact audit skipped: {exc}", "warn")
        project = store.load_project(project_id)

    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Script generation produced no scenes")

    # 4. Visual search for all scenes (32–52%)
    missing_visuals = any(not isinstance((scene.get("visual") or {}).get("selected"), dict) for scene in scenes)
    if missing_visuals:
        report(32, "Searching visuals for every scene")
        store.set_stage(project_id, "visuals", 32, "Searching visuals for every scene", status="searching")
        visuals.search_all(project)
        check_cancelled()
        project = store.load_project(project_id)

    # 5. Auto-approve storyboard for this automated run
    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "approval": {"approved": True, "approved_at": now_iso(), "auto": True},
                "error": None,
            }
        ),
    )
    store.log(project_id, "approval", "Storyboard auto-approved by automated pipeline")

    # 6. Voice synthesis + timeline (52–74%)
    needs_voice = any(not scene.get("voice") for scene in (store.load_project(project_id).get("scenes") or []))
    if needs_voice:
        check_cancelled()
        report(52, "Synthesizing narration")
        voice_job(
            project_id,
            progress=lambda pct, text: report(52 + int(22 * max(0, min(100, pct)) / 100), text),
        )
    else:
        refresh_timeline(project_id, status="timeline_ready")

    # 7. Render master video + automated QA (74–100%)
    check_cancelled()
    report(74, "Rendering master video")
    outcome = render_job(
        project_id,
        progress=lambda pct, text: report(74 + int(26 * max(0, min(100, pct)) / 100), text),
    )
    final_project = store.load_project(project_id)
    store.log(
        project_id,
        "pipeline",
        f"Automated pipeline completed through Render & QA ({(outcome.get('qa') or {}).get('status')})",
    )
    report(100, f"Render complete · QA {(outcome.get('qa') or {}).get('status', 'done')}")
    return {
        "topic": final_project.get("topic"),
        **outcome,
    }


def _batch_candidates(discovery: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    """Select distinct, source-backed headlines for the short-video package."""
    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_topics: set[str] = set()

    def add(item: dict[str, Any]) -> None:
        topic = str(item.get("topic") or item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        topic_key = topic.casefold()
        if topic and url.startswith(("http://", "https://")) and url not in seen_urls and topic_key not in seen_topics:
            candidates.append({**item, "topic": topic, "url": url})
            seen_urls.add(url)
            seen_topics.add(topic_key)

    for candidate in discovery.get("candidates") or []:
        if isinstance(candidate, dict):
            add(candidate)
    for source in discovery.get("sources") or []:
        if isinstance(source, dict):
            add(source)
        if len(candidates) >= limit:
            break
    if len(candidates) < limit:
        raise ValueError(f"Only found {len(candidates)} distinct current news stories; need {limit} to create the short-video set.")
    return candidates[:limit]


def batch_pipeline_job(
    project_id: str,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Create and render three news Shorts followed by a multi-story long video."""
    root = store.load_project(project_id)
    request_text = str(root.get("search_request") or root.get("topic") or "").strip()
    if not request_text:
        raise ValueError("A topic or search request is required for the video package")

    check_cancelled()
    discovery = editorial.discover_trending_topics(request_text, limit=8)
    candidates = _batch_candidates(discovery)
    source_urls: list[str] = []
    for item in candidates:
        url = str(item.get("url") or "").strip()
        if url.startswith(("http://", "https://")) and url not in source_urls:
            source_urls.append(url)
        if len(source_urls) == 6:
            break
    for url in root.get("sources_input") or []:
        clean_url = str(url).strip()
        if clean_url.startswith(("http://", "https://")) and clean_url not in source_urls:
            source_urls.append(clean_url)
        if len(source_urls) == 6:
            break
    for item in discovery.get("sources") or []:
        url = str(item.get("url") or "").strip()
        if url.startswith(("http://", "https://")) and url not in source_urls:
            source_urls.append(url)
        if len(source_urls) == 6:
            break

    long_topic = f"{discovery.get('focus') or request_text} news roundup".strip()
    long_instructions = "\n\n".join(
        part
        for part in (
            str(root.get("instructions") or "").strip(),
            "Cover multiple distinct recent news stories from the supplied sources. Include substantially more stories and context than any individual Short; clearly separate stories and do not invent facts.",
        )
        if part
    )
    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "topic": long_topic,
                "request_mode": "topic",
                "search_resolved": True,
                "format": "long",
                "target_duration": max(300, min(420, int(item.get("target_duration") or 360))),
                "sources_input": source_urls,
                "instructions": long_instructions,
                "batch_candidates": candidates,
                "batch_projects": [],
                "error": None,
            }
        ),
    )

    projects: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidates, 1):
        short = store.create_project(
            topic=candidate["topic"],
            fmt="short",
            tone=str(root.get("tone") or "authoritative"),
            target_duration=50,
            sources=[candidate["url"]],
            instructions="\n\n".join(
                part
                for part in (
                    str(root.get("instructions") or "").strip(),
                    "Cover only this news story. Target 120-140 spoken words for a video around 50 seconds, and keep the finished video at or under 60 seconds.",
                )
                if part
            ),
            request_mode="topic",
            video_pack="single",
            batch_root_id=project_id,
        )
        short["batch_index"] = index
        short["batch_story"] = candidate
        store.save_project(short)
        projects.append(short)

    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "batch_root_id": project_id,
                "batch_candidates": candidates,
                "batch_projects": [project["id"] for project in projects] + [project_id],
            }
        ),
    )

    all_project_ids = [project["id"] for project in projects] + [project_id]
    try:
        total = len(all_project_ids)
        for index, video in enumerate([*projects, store.load_project(project_id)]):
            check_cancelled()
            label = "long roundup" if video["id"] == project_id else f"Short {index + 1} of 3"
            base = int(index * 100 / total)
            store.set_stage(
                project_id,
                "batch",
                base,
                f"Creating {label}: {video['topic']}",
                status="researching",
            )

            def report_child(pct: int, text: str, offset: int = base, name: str = label) -> None:
                check_cancelled()
                aggregate = min(99, offset + int(max(0, min(100, pct)) / total))
                store.set_stage(project_id, "batch", aggregate, f"{name} · {text}", status="researching")
                if progress:
                    progress(aggregate, f"{name} · {text}")

            auto_pipeline_job(video["id"], progress=report_child)
            check_cancelled()
        final_project = store.load_project(project_id)
        final_status = "ready" if (final_project.get("qa") or {}).get("status") in {"pass", "warn"} else "qa_failed"
        store.update_project(
            project_id,
            lambda item: item.update(
                {
                    "batch_completed": all_project_ids,
                    "batch_status": "done",
                    "status": final_status,
                    "stage": "batch",
                    "progress": 100,
                    "stage_message": "All four videos are ready",
                }
            ),
        )
        return {
            "projects": all_project_ids,
            "shorts": [project["id"] for project in projects],
            "long": project_id,
        }
    except JobCancelled:
        for video_id in all_project_ids:
            video = store.load_project(video_id)
            if video.get("status") not in {"ready", "qa_failed", "failed"}:
                store.update_project(
                    video_id,
                    lambda item: item.update(
                        {
                            "status": "stopped",
                            "stage": "stopped",
                            "stage_message": "Stopped by user",
                            "error": None,
                        }
                    ),
                )
        store.update_project(project_id, lambda item: item.update({"batch_status": "stopped"}))
        raise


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
        check_cancelled()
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
        check_cancelled()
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
        check_cancelled()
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
        check_cancelled()
        if progress:
            progress(pct, text)

    project = store.load_project(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before rendering")
    review_issues = editorial._review_script_coherence(
        project, project.get("research") or {}, scenes
    )
    if review_issues:
        message = "Script failed editorial coherence review: " + "; ".join(review_issues)
        store.log(project_id, "script", message, "error")
        raise ValueError(message)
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
    check_cancelled()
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
    platforms: list[str] | None = None,
    title: str | None = None,
    caption: str | None = None,
    tags: list[str] | None = None,
    privacy: str = "private",
    upload: bool = False,
    browser_upload: bool = False,
    browser: str = "chrome",
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    from studio import browser_upload as browser_upload_mod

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
    target_platforms = browser_upload_mod.normalize_platforms(platforms if platforms else platform, fallback=platform)
    primary_platform = target_platforms[0]
    exports_dir = project_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    report(15, "Copying master video and thumbnail")
    video_path = exports_dir / f"{export_slug}.mp4"
    if video_path.resolve() != final.resolve():
        shutil.copy2(final, video_path)

    # Copy custom thumbnail (if uploaded) or rendered thumbnail so all platforms receive it.
    custom_thumb = store.project_file(project_id, render.get("custom_thumbnail"))
    rendered_thumb = store.project_file(project_id, render.get("thumbnail") or "render/thumb.jpg")
    source_thumb = custom_thumb if (custom_thumb and custom_thumb.exists()) else rendered_thumb
    thumb_path: Path | None = None
    if source_thumb and source_thumb.exists():
        ext = source_thumb.suffix.lower() if source_thumb.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} else ".jpg"
        thumb_path = exports_dir / f"{export_slug}_thumb{ext}"
        if thumb_path.resolve() != source_thumb.resolve():
            shutil.copy2(source_thumb, thumb_path)

    report(45, "Building publishing metadata")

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
    platform_hint = " · ".join(
        browser_upload_mod.PLATFORM_LABELS.get(p, p) for p in target_platforms
    ) + f" · {aspect}"
    hashtags = ["#" + re.sub(r"[^A-Za-z0-9_]", "", tag) for tag in tag_list if re.sub(r"[^A-Za-z0-9_]", "", tag)]
    metadata: dict[str, Any] = {
        "id": export_slug,
        "project_id": project_id,
        "title": export_title,
        "platform": primary_platform,
        "platforms": target_platforms,
        "platform_hint": platform_hint,
        "privacy": privacy if privacy in {"private", "unlisted", "public"} else "private",
        "description": description,
        "tags": tag_list,
        "hashtags": hashtags,
        "video": {
            "file": video_path.name,
            "width": render.get("width"),
            "height": render.get("height"),
            "fps": render.get("fps"),
            "duration": render.get("duration"),
            "size": video_path.stat().st_size,
        },
        "thumbnail_file": thumb_path.name if thumb_path else None,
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
        "browser_upload": None,
        "upload_results": [],
        "created_at": now_iso(),
    }
    store.log(project_id, "export", f"Export prepared: {video_path.name} ({', '.join(target_platforms)})")

    if upload and "youtube" in target_platforms and not browser_upload:
        report(70, "Uploading to YouTube via API")
        try:
            import youtube_upload

            video_id = youtube_upload.upload(
                {
                    "id": export_slug,
                    "title": export_title,
                    "description": browser_upload_mod.format_caption(description, hashtags),
                    "tags": tag_list,
                    "privacy": metadata["privacy"],
                    "kind": "short" if project.get("format") != "long" else "long",
                },
                exports_dir,
            )
            metadata["youtube_uploaded"] = bool(video_id)
            metadata["youtube_video_id"] = video_id
            metadata["upload_results"].append(
                {
                    "platform": "youtube",
                    "label": "YouTube",
                    "status": "uploaded" if video_id else "failed",
                    "mode": "api",
                    "url": video_id,
                    "message": f"Uploaded to YouTube: {video_id}" if video_id else "YouTube API upload did not return a URL.",
                }
            )
        except Exception as exc:  # noqa: BLE001 - surface upload failure to the UI
            raise RuntimeError(f"YouTube upload failed: {exc}") from exc

    if browser_upload:
        report(78, f"Launching {browser.title()} for {', '.join(browser_upload_mod.PLATFORM_LABELS.get(p, p) for p in target_platforms)}")
        outcome = browser_upload_mod.upload_with_browser(
            target_platforms,
            browser=browser,
            video_path=video_path,
            thumb_path=thumb_path,
            title=export_title,
            description=description,
            hashtags=hashtags,
            tags=tag_list,
            exports_dir=exports_dir,
            privacy=metadata["privacy"],
        )
        metadata["browser_upload"] = {
            "browser": outcome["browser"],
            "mode": outcome["mode"],
            "clipboard_copied": outcome["clipboard_copied"],
            "folder_revealed": outcome["folder_revealed"],
            "upload_pack_file": outcome["upload_pack_file"],
        }
        metadata["upload_results"].extend(outcome["results"])
        youtube_result = next(
            (item for item in outcome["results"] if item.get("platform") == "youtube"),
            None,
        )
        metadata["youtube_uploaded"] = bool(youtube_result and youtube_result.get("status") == "uploaded")
        store.log(
            project_id,
            "export",
            f"Browser upload launched ({outcome['browser']}, {outcome['mode']}) for {', '.join(target_platforms)}",
        )
    else:
        pack_path = browser_upload_mod.write_upload_pack(
            exports_dir,
            platforms=target_platforms,
            title=export_title,
            description=description,
            hashtags=hashtags,
            tags=tag_list,
            video_path=video_path,
            thumb_path=thumb_path,
            privacy=metadata["privacy"],
        )
        metadata["upload_pack_file"] = pack_path.name

    (exports_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    (exports_dir / "creative_quality.json").write_text(
        json.dumps(metadata["creative_quality"], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    project_meta = {
        **metadata,
        "video_path": store.relative_path(video_path),
        "video_url": f"/api/projects/{project_id}/exports/{video_path.name}",
        "thumbnail_url": f"/api/projects/{project_id}/exports/{thumb_path.name}" if thumb_path else None,
        "upload_pack_url": f"/api/projects/{project_id}/exports/upload_pack.txt",
        "creative_quality_url": f"/api/projects/{project_id}/exports/creative_quality.json",
    }
    def mutate(item: dict[str, Any]) -> None:
        item["export"] = project_meta
        if (item.get("qa") or {}).get("status") != "fail":
            item["status"] = "ready"
        item["stage"] = "export"
        item["progress"] = 100
        item["stage_message"] = (
            f"Upload attempted in {browser.title()} for {len(target_platforms)} site(s)"
            if browser_upload
            else "Export ready for publishing"
        )
        item["error"] = None

    store.update_project(project_id, mutate)
    report(100, "Ready")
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
