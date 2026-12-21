"""FastAPI control plane for Silicon Sutra Production Studio.

Run with:  python -m studio.server      (or python studio/server.py)
Serves the JSON API under /api and the built React studio from studio/web/dist.
Secrets stay server-side; /api/config exposes only presence flags and model names.
"""

from __future__ import annotations

import mimetypes
import re
import shutil
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import config
from studio import editorial, gemini, jobs, qa, store, visuals
from studio.util import now_iso

APP_VERSION = "2.0.0"
WEB_DIST = config.BASE / "studio" / "web" / "dist"

app = FastAPI(title="Silicon Sutra Production Studio", version=APP_VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json")


# --- Errors ----------------------------------------------------------------------


@app.exception_handler(ValueError)
async def _value_error_handler(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(FileNotFoundError)
async def _not_found_handler(_: Request, exc: FileNotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(RuntimeError)
async def _runtime_error_handler(_: Request, exc: RuntimeError) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": str(exc)})


# --- Helpers ---------------------------------------------------------------------


def _project_or_404(project_id: str) -> dict[str, Any]:
    try:
        return store.load_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _public_scene(project_id: str, scene: dict[str, Any]) -> dict[str, Any]:
    item = dict(scene)
    visual = dict(scene.get("visual") or {})
    selected = visual.get("selected")
    visual["selected"] = visuals.public_asset(selected) if isinstance(selected, dict) else None
    visual["alternatives"] = [
        visuals.public_asset(asset)
        for asset in (visual.get("alternatives") or [])
        if isinstance(asset, dict) and asset.get("asset_id") != (selected or {}).get("asset_id")
    ]
    item["visual"] = visual
    sid = scene.get("scene_id") or ""
    part = (scene.get("render") or {}).get("part")
    part_path = store.project_file(project_id, part) if part else None
    item["has_part"] = bool(part_path and part_path.exists())
    item["part_url"] = f"/api/projects/{project_id}/file/scene/{sid}" if item["has_part"] else None
    voice = scene.get("voice") or {}
    voice_path = store.project_file(project_id, voice.get("path"))
    item["has_voice"] = bool(voice_path and voice_path.exists())
    item["audio_url"] = f"/api/projects/{project_id}/audio/{sid}.wav" if item["has_voice"] else None
    # Word timings can be large and are not needed by the UI.
    if isinstance(item.get("voice"), dict):
        item["voice"] = {key: value for key, value in item["voice"].items() if key != "words"}
    return item


def project_view(project: dict[str, Any]) -> dict[str, Any]:
    project_id = project["id"]
    view = dict(project)
    view["scenes"] = [_public_scene(project_id, scene) for scene in project.get("scenes") or []]
    view["summary"] = editorial.project_summary(project)
    view["exports"] = jobs.export_listing(project)
    view["jobs"] = jobs.list_jobs(project_id, limit=6)
    render = project.get("render") or {}
    if render:
        render = dict(render)
        render["video_url"] = f"/api/projects/{project_id}/file/video"
        render["thumbnail_url"] = f"/api/projects/{project_id}/file/thumb?t={int(float(render.get('rendered_at') or 0))}"
        render["download_url"] = f"/api/projects/{project_id}/download/video"
        view["render"] = render
    return view


def _submit(project_id: str, kind: str, fn: Any, *, heavy: bool = False, message: str = "Queued") -> dict[str, Any]:
    _project_or_404(project_id)
    job = jobs.submit_job(project_id, kind, fn, heavy=heavy, message=message)
    store.log(project_id, kind, f"Job queued: {kind}", data={"job_id": job["id"]})
    return {"job": job, "project_id": project_id}


def _safe_file(path: Path, media_type: str | None = None, filename: str | None = None, *, download: bool = False) -> FileResponse:
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    headers = {"Cache-Control": "no-store"}
    if media_type:
        return FileResponse(path, media_type=media_type, filename=filename, headers=headers, content_disposition_type="attachment" if download else "inline")
    guessed = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=guessed, filename=filename, headers=headers, content_disposition_type="attachment" if download else "inline")


def _config_public() -> dict[str, Any]:
    status = gemini.config_status()
    return {
        "channel": config.CHANNEL_NAME,
        "version": APP_VERSION,
        "providers": {
            "gemini": {"configured": status["gemini"], "model": status["gemini_model"], "key_hint": status["gemini_key_hint"], "image_model": status["gemini_image_model"]},
            "pixabay": {"configured": status["pixabay"]},
            "pexels": {"configured": status["pexels"]},
            "youtube": {"configured": status["youtube"]},
            "remotion": {"enabled": status["remotion"]},
            "ffmpeg": {"installed": bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))},
        },
        "formats": [
            {"id": "reel", "label": "Instagram Reel", "aspect": "9:16", "resolution": "1080×1920", "target": "45–60s", "scenes": "6–9"},
            {"id": "short", "label": "YouTube Short", "aspect": "9:16", "resolution": "1080×1920", "target": "45–60s", "scenes": "6–9"},
            {"id": "long", "label": "Long-form explainer", "aspect": "16:9", "resolution": "1920×1080", "target": "5–7 min", "scenes": "20–30"},
        ],
        "tones": ["authoritative", "conversational", "analytical", "urgent"],
        "platforms": [
            {"id": "instagram", "label": "Instagram Reels"},
            {"id": "youtube", "label": "YouTube Shorts"},
            {"id": "tiktok", "label": "TikTok"},
        ],
        "voice": {"identity": "Myyownvoice", "engine": "xtts", "locked": True},
    }


# --- Health / config / dashboard -------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "channel": config.CHANNEL_NAME,
        "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "web_built": (WEB_DIST / "index.html").exists(),
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return _config_public()


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    all_projects = store.list_projects(500)
    active = {"researching", "scripting", "auditing", "searching", "voicing", "rendering", "qa", "qa_pending"}
    in_production = {"script_ready", "storyboard_ready", "approved", "timeline_ready"}
    counts = {
        "total": len(all_projects),
        "ready": sum(1 for item in all_projects if item.get("status") == "ready"),
        "in_production": sum(1 for item in all_projects if item.get("status") in in_production),
        "working": sum(1 for item in all_projects if item.get("status") in active),
        "needs_attention": sum(1 for item in all_projects if item.get("status") in {"qa_failed", "failed"}),
        "drafts": sum(1 for item in all_projects if item.get("status") == "draft"),
    }
    scored = [item["qa_score"] for item in all_projects if isinstance(item.get("qa_score"), (int, float))]
    quick = [item for item in all_projects if item.get("status") != "ready"][:4]
    if len(quick) < 4:
        quick += [item for item in all_projects if item.get("status") == "ready"][: 4 - len(quick)]
    return {
        "counts": counts,
        "totals": {
            "rendered_seconds": round(sum(float(item.get("duration") or 0) for item in all_projects), 1),
            "avg_qa_score": round(sum(scored) / len(scored), 1) if scored else None,
            "scenes": sum(int(item.get("scene_count") or 0) for item in all_projects),
        },
        "recent": all_projects[:8],
        "quick_start": quick[:4],
        "media": store.media_stats(),
        "providers": _config_public()["providers"],
        "jobs": jobs.list_jobs(limit=6),
        "pipeline": [
            {"id": "research", "label": "Research", "detail": "Sources + factual brief"},
            {"id": "script", "label": "Script", "detail": "Narration, scenes, fact audit"},
            {"id": "visuals", "label": "Visuals", "detail": "Search, score, storyboard"},
            {"id": "approve", "label": "Approve", "detail": "Human review gate"},
            {"id": "voice", "label": "Voice", "detail": "Locked clone + word timing"},
            {"id": "render", "label": "Render", "detail": "FFmpeg + captions + mix"},
            {"id": "qa", "label": "QA", "detail": "Automated checks + repair"},
            {"id": "export", "label": "Export", "detail": "Metadata + publishing pack"},
        ],
    }


# --- Projects --------------------------------------------------------------------


@app.get("/api/projects")
def list_projects(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    items = store.list_projects(limit)
    return {"projects": items, "count": len(items)}


@app.post("/api/projects", status_code=201)
def create_project(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    sources = payload.get("sources")
    if isinstance(sources, str):
        sources = [line.strip() for line in re.split(r"[\n,]+", sources) if line.strip()]
    if not isinstance(sources, list):
        sources = []
    sources = [str(item).strip() for item in sources if str(item).strip() and re.match(r"^https?://", str(item).strip())][:6]
    project = store.create_project(
        topic=str(payload.get("topic") or ""),
        fmt=str(payload.get("format") or "reel"),
        tone=str(payload.get("tone") or "authoritative"),
        target_duration=int(payload.get("target_duration") or 55),
        sources=sources,
        instructions=str(payload.get("instructions") or ""),
    )
    return {"project": project_view(project)}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    return {"project": project_view(_project_or_404(project_id))}


def _invalidate_downstream(project: dict[str, Any]) -> None:
    project.update(
        {
            "research": None,
            "script": None,
            "audit": None,
            "scenes": [],
            "voice": project.get("voice") or {},
            "timeline": None,
            "render": None,
            "qa": None,
            "approval": {"approved": False, "approved_at": None},
            "status": "draft",
            "stage": "draft",
            "progress": 0,
            "stage_message": "Ready to research",
            "error": None,
        }
    )


@app.patch("/api/projects/{project_id}")
def patch_project(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project = _project_or_404(project_id)

    def mutate(item: dict[str, Any]) -> None:
        structural_changed = False
        if "topic" in payload:
            topic = str(payload["topic"] or "").strip()
            if not topic:
                raise ValueError("Topic cannot be empty")
            if topic != item.get("topic"):
                item["topic"] = topic
                structural_changed = True
        if "format" in payload and payload["format"] in {"reel", "short", "long"} and payload["format"] != item.get("format"):
            item["format"] = payload["format"]
            structural_changed = True
        if "tone" in payload and str(payload["tone"]).strip():
            if str(payload["tone"]) != item.get("tone"):
                item["tone"] = str(payload["tone"])
                structural_changed = True
        if "target_duration" in payload:
            try:
                duration = int(payload["target_duration"])
            except (TypeError, ValueError):
                raise ValueError("target_duration must be an integer")
            upper = 600 if item.get("format") == "long" else 90
            item["target_duration"] = max(20, min(upper, duration))
        if "instructions" in payload:
            instructions = str(payload["instructions"] or "").strip()
            if instructions != item.get("instructions"):
                item["instructions"] = instructions
                structural_changed = True
        if "sources_input" in payload:
            raw = payload["sources_input"]
            if isinstance(raw, str):
                raw = re.split(r"[\n,]+", raw)
            sources = [str(s).strip() for s in (raw or []) if str(s).strip() and re.match(r"^https?://", str(s).strip())][:6]
            if sources != (item.get("sources_input") or []):
                item["sources_input"] = sources
                structural_changed = True
        voice_patch = payload.get("voice") if isinstance(payload.get("voice"), dict) else None
        voice_changed = False
        if voice_patch:
            voice = dict(item.get("voice") or {})
            if "mode" in voice_patch:
                mode = str(voice_patch["mode"]).strip().lower()
                if mode not in {"clone", "blend"}:
                    raise ValueError("voice.mode must be 'clone' or 'blend'")
                if mode != voice.get("mode"):
                    voice["mode"] = mode
                    voice_changed = True
            if "speed" in voice_patch:
                try:
                    speed = max(0.75, min(1.3, float(voice_patch["speed"])))
                except (TypeError, ValueError):
                    raise ValueError("voice.speed must be a number")
                if abs(speed - float(voice.get("speed") or 1.0)) > 0.001:
                    voice["speed"] = round(speed, 2)
                    voice_changed = True
            item["voice"] = voice
        if structural_changed:
            _invalidate_downstream(item)
            store.log(project_id, "project", "Project brief changed; downstream stages reset")
        elif voice_changed:
            for scene in item.get("scenes") or []:
                scene["voice"] = None
                scene["render"] = None
                scene["qa"] = {"status": "pending", "issues": []}
            item["render"] = None
            item["qa"] = None
            item["timeline"] = None
            item["approval"] = {"approved": False, "approved_at": None}
            item["status"] = "storyboard_ready" if item.get("scenes") else "draft"
            item["stage"] = "voice"
            item["stage_message"] = "Voice settings changed; synthesize narration again"
            item["error"] = None
            store.log(project_id, "voice", "Voice settings changed; narration needs re-synthesis")

    store.update_project(project_id, mutate)
    return {"project": project_view(store.load_project(project_id))}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, Any]:
    _project_or_404(project_id)
    busy = [job for job in jobs.list_jobs(project_id, limit=10) if job["status"] in {"queued", "running"}]
    if busy:
        raise HTTPException(status_code=409, detail="A job is still running for this project. Wait for it to finish before deleting.")
    store.delete_project(project_id)
    return {"deleted": project_id}


# --- Editorial endpoints -----------------------------------------------------------


@app.post("/api/projects/{project_id}/research", status_code=202)
def post_research(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    force = bool(payload.get("force"))
    return _submit(
        project_id, "research",
        lambda progress: jobs.research_job(project_id, force=force, progress=progress),
        heavy=False, message="Researching topic",
    )


@app.post("/api/projects/{project_id}/script", status_code=202)
def post_script(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    instructions = str(payload.get("instructions") or "")
    force = bool(payload.get("force")) or bool((_project_or_404(project_id).get("script")) and instructions)
    return _submit(
        project_id, "script",
        lambda progress: jobs.script_job(project_id, instructions=instructions, force=force, progress=progress),
        heavy=False, message="Writing script and scene plan",
    )


@app.post("/api/projects/{project_id}/script/audit", status_code=202)
def post_audit(project_id: str) -> dict[str, Any]:
    _project_or_404(project_id)
    return _submit(
        project_id, "audit",
        lambda progress: jobs.audit_job(project_id, progress=progress),
        heavy=False, message="Fact-checking the script",
    )


@app.post("/api/projects/{project_id}/script/regenerate", status_code=202)
def post_script_regenerate(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    scene_id = str(payload.get("scene_id") or "").strip()
    if not scene_id:
        raise ValueError("scene_id is required")
    instructions = str(payload.get("instructions") or "")
    return _submit(
        project_id, "script",
        lambda progress: jobs.regenerate_script_scene_job(project_id, scene_id, instructions=instructions, progress=progress),
        heavy=False, message=f"Rewriting {scene_id}",
    )


@app.patch("/api/projects/{project_id}/scenes/{scene_id}")
def patch_scene(project_id: str, scene_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project = _project_or_404(project_id)
    scene = editorial.update_scene_fields(project, scene_id, payload)
    def mutate(item: dict[str, Any]) -> None:
        item["approval"] = {"approved": False, "approved_at": None}
        has_visuals = any(isinstance((s.get("visual") or {}).get("selected"), dict) for s in item.get("scenes") or [])
        item["status"] = "storyboard_ready" if has_visuals else "script_ready"

    store.update_project(project_id, mutate)
    fresh = store.load_project(project_id)
    updated = next(s for s in fresh["scenes"] if s["scene_id"] == scene_id)
    return {"scene": _public_scene(project_id, updated), "project": project_view(fresh)}


@app.post("/api/projects/{project_id}/scenes/{scene_id}/regenerate", status_code=202)
def post_scene_regenerate(project_id: str, scene_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    if not any(scene.get("scene_id") == scene_id for scene in project.get("scenes") or []):
        raise HTTPException(status_code=404, detail=f"Scene not found: {scene_id}")
    instructions = str(payload.get("instructions") or "")
    return _submit(
        project_id, "script",
        lambda progress: jobs.regenerate_script_scene_job(project_id, scene_id, instructions=instructions, progress=progress),
        heavy=False, message=f"Regenerating {scene_id}",
    )


# --- Visual endpoints --------------------------------------------------------------


@app.post("/api/projects/{project_id}/visuals/search-all", status_code=202)
def post_visuals_search_all(project_id: str) -> dict[str, Any]:
    project = _project_or_404(project_id)
    if not project.get("scenes"):
        raise ValueError("Generate a script before searching visuals")
    return _submit(
        project_id, "visuals",
        lambda progress: jobs.search_all_job(project_id, progress=progress),
        heavy=False, message="Searching visuals for every scene",
    )


@app.post("/api/projects/{project_id}/scenes/{scene_id}/visuals/search", status_code=202)
def post_scene_visual_search(project_id: str, scene_id: str) -> dict[str, Any]:
    project = _project_or_404(project_id)
    if not any(scene.get("scene_id") == scene_id for scene in project.get("scenes") or []):
        raise HTTPException(status_code=404, detail=f"Scene not found: {scene_id}")
    return _submit(
        project_id, "visuals",
        lambda progress: jobs.search_scene_job(project_id, scene_id, progress=progress),
        heavy=False, message=f"Searching visuals for {scene_id}",
    )


@app.post("/api/projects/{project_id}/scenes/{scene_id}/visuals/select", status_code=202)
def post_scene_visual_select(project_id: str, scene_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    asset_id = str(payload.get("asset_id") or "").strip()
    if not asset_id:
        raise ValueError("asset_id is required")
    project = _project_or_404(project_id)
    if not any(scene.get("scene_id") == scene_id for scene in project.get("scenes") or []):
        raise HTTPException(status_code=404, detail=f"Scene not found: {scene_id}")
    return _submit(
        project_id, "visuals",
        lambda progress: jobs.select_asset_job(project_id, scene_id, asset_id, progress=progress),
        heavy=False, message=f"Downloading selected visual for {scene_id}",
    )


# --- Approval / voice / timeline / render --------------------------------------------


@app.post("/api/projects/{project_id}/approve")
def post_approve(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    approved = bool(payload.get("approved", True))
    if approved:
        scenes = project.get("scenes") or []
        if not scenes:
            raise ValueError("Generate a script before approving the storyboard")
        missing = [
            scene.get("scene_id") for scene in scenes
            if not isinstance((scene.get("visual") or {}).get("selected"), dict)
        ]
        if missing:
            raise HTTPException(
                status_code=409,
                detail=f"Every scene needs a selected visual before approval. Missing: {', '.join(missing)}",
            )

    def mutate(item: dict[str, Any]) -> None:
        item["approval"] = {"approved": approved, "approved_at": now_iso() if approved else None}
        if approved:
            item["status"] = "approved"
        elif item.get("status") == "approved":
            item["status"] = "storyboard_ready"
        item["error"] = None

    store.update_project(project_id, mutate)
    store.log(project_id, "approval", "Storyboard approved for voice and render" if approved else "Storyboard approval withdrawn")
    return {"project": project_view(store.load_project(project_id))}


@app.post("/api/projects/{project_id}/voice", status_code=202)
def post_voice(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before synthesizing voice")
    settings = store.load_settings()
    approved = bool((project.get("approval") or {}).get("approved"))
    auto = bool(settings.get("auto_approve"))
    if not (approved or auto):
        raise HTTPException(status_code=409, detail="Approve the storyboard before synthesizing voice (or enable auto-approve in Settings).")
    scene_ids = payload.get("scene_ids")
    if scene_ids is not None and not isinstance(scene_ids, list):
        raise ValueError("scene_ids must be a list")
    active = [job for job in jobs.list_jobs(project_id, limit=10) if job["status"] in {"queued", "running"} and job["kind"] in {"render", "voice"}]
    if active:
        raise HTTPException(status_code=409, detail="A voice or render job is already running for this project.")
    return _submit(
        project_id, "voice",
        lambda progress: jobs.voice_job(project_id, scene_ids=[str(s) for s in scene_ids] if scene_ids else None, progress=progress),
        heavy=True, message="Synthesizing narration with the locked voice clone",
    )


@app.post("/api/projects/{project_id}/voice/preview", status_code=202)
def post_voice_preview(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ValueError("Preview text is required")
    _project_or_404(project_id)
    mode = payload.get("mode")
    speed = payload.get("speed")
    return _submit(
        project_id, "voice",
        lambda progress: (progress(15, "Rendering voice preview"), jobs.voice_preview(project_id, text, mode=mode, speed=speed))[1],
        heavy=True, message="Rendering voice preview",
    )


@app.get("/api/voices")
def get_voices() -> dict[str, Any]:
    return jobs.voices_info()


@app.post("/api/projects/{project_id}/timeline")
def post_timeline(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    if not project.get("scenes"):
        raise ValueError("Generate a script before building the timeline")
    timeline = jobs.refresh_timeline(project_id)
    store.set_stage(project_id, "timeline", 100, "Timeline updated")
    return {"timeline": timeline, "project": project_view(store.load_project(project_id))}


@app.post("/api/projects/{project_id}/render", status_code=202)
def post_render(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before rendering")
    settings = store.load_settings()
    approved = bool((project.get("approval") or {}).get("approved"))
    auto = bool(settings.get("auto_approve"))
    if not (approved or auto):
        raise HTTPException(status_code=409, detail="Approve the storyboard before rendering (or enable auto-approve in Settings).")
    scene_ids = payload.get("scene_ids")
    if scene_ids is not None:
        if not isinstance(scene_ids, list) or not scene_ids:
            raise ValueError("scene_ids must be a non-empty list when provided")
        scene_ids = [str(item) for item in scene_ids]
        known = {scene.get("scene_id") for scene in scenes}
        unknown = [sid for sid in scene_ids if sid not in known]
        if unknown:
            raise HTTPException(status_code=404, detail=f"Unknown scene id(s): {', '.join(unknown)}")
    active = [job for job in jobs.list_jobs(project_id, limit=10) if job["status"] in {"queued", "running"} and job["kind"] in {"render", "voice"}]
    if active:
        raise HTTPException(status_code=409, detail="A voice or render job is already running for this project.")
    return _submit(
        project_id, "render",
        lambda progress: jobs.render_job(project_id, scene_ids=scene_ids, progress=progress),
        heavy=True, message="Rendering video",
    )


@app.get("/api/projects/{project_id}/qa")
def get_qa(project_id: str) -> dict[str, Any]:
    project = _project_or_404(project_id)
    summary = project.get("qa")
    return {"qa": summary, "status": (summary or {}).get("status", "not_run")}


@app.post("/api/projects/{project_id}/qa/run", status_code=202)
def post_qa_run(project_id: str) -> dict[str, Any]:
    _project_or_404(project_id)
    return _submit(
        project_id, "qa",
        lambda progress: jobs.qa_job(project_id, progress=progress),
        heavy=True, message="Running automated QA",
    )


@app.post("/api/projects/{project_id}/qa/regenerate", status_code=202)
def post_qa_regenerate(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    _project_or_404(project_id)
    scene_ids = payload.get("scene_ids")
    if scene_ids is not None and not isinstance(scene_ids, list):
        raise ValueError("scene_ids must be a list")
    return _submit(
        project_id, "qa_regenerate",
        lambda progress: jobs.qa_regenerate_job(project_id, scene_ids=[str(s) for s in scene_ids] if scene_ids else None, progress=progress),
        heavy=True, message="Regenerating failed scenes and re-running QA",
    )


@app.post("/api/projects/{project_id}/export", status_code=202)
def post_export(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    project = _project_or_404(project_id)
    render = project.get("render") or {}
    final = store.project_file(project_id, render.get("path") or "render/final.mp4")
    if not render or final is None or not final.exists():
        raise ValueError("Render the video before exporting")
    if (project.get("qa") or {}).get("status") == "fail":
        raise HTTPException(status_code=409, detail="QA has blocking issues. Regenerate the failed scenes before exporting.")
    platform = str(payload.get("platform") or "instagram")
    title = payload.get("title")
    caption = payload.get("caption")
    tags = payload.get("tags")
    if isinstance(tags, str):
        tags = [part.strip() for part in re.split(r"[,\n]+", tags) if part.strip()]
    if tags is not None and not isinstance(tags, list):
        tags = None
    privacy = str(payload.get("privacy") or "private")
    upload = bool(payload.get("upload"))
    return _submit(
        project_id, "export",
        lambda progress: jobs.export_job(project_id, platform=platform, title=title, caption=caption, tags=tags, privacy=privacy, upload=upload, progress=progress),
        heavy=True, message="Preparing export",
    )


@app.get("/api/projects/{project_id}/logs")
def get_logs(project_id: str, limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
    _project_or_404(project_id)
    return {"logs": store.read_logs(project_id, limit)}


@app.get("/api/projects/{project_id}/jobs")
def get_project_jobs(project_id: str, limit: int = Query(12, ge=1, le=50)) -> dict[str, Any]:
    _project_or_404(project_id)
    return {"jobs": jobs.list_jobs(project_id, limit)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return {"job": job}


# --- Project files ---------------------------------------------------------------------


@app.get("/api/projects/{project_id}/file/video")
def file_video(project_id: str) -> FileResponse:
    project = _project_or_404(project_id)
    path = store.project_file(project_id, (project.get("render") or {}).get("path") or "render/final.mp4")
    return _safe_file(path, "video/mp4")


@app.get("/api/projects/{project_id}/download/video")
def download_video(project_id: str) -> FileResponse:
    project = _project_or_404(project_id)
    render = project.get("render") or {}
    path = store.project_file(project_id, render.get("path") or "render/final.mp4")
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", str((project.get("script") or {}).get("title") or project.get("topic") or project_id)).strip("-")[:60] or project_id
    return _safe_file(path, "video/mp4", filename=f"{name}.mp4", download=True)


@app.get("/api/projects/{project_id}/file/thumb")
def file_thumb(project_id: str) -> FileResponse:
    project = _project_or_404(project_id)
    path = store.project_file(project_id, (project.get("render") or {}).get("thumbnail") or "render/thumb.jpg")
    return _safe_file(path, "image/jpeg")


@app.get("/api/projects/{project_id}/file/scene/{scene_id}")
def file_scene(project_id: str, scene_id: str) -> FileResponse:
    project = _project_or_404(project_id)
    scene = next((item for item in project.get("scenes") or [] if item.get("scene_id") == scene_id), None)
    if scene is None:
        raise HTTPException(status_code=404, detail=f"Scene not found: {scene_id}")
    part = store.project_file(project_id, (scene.get("render") or {}).get("part"))
    if part is None:
        raise HTTPException(status_code=404, detail="Scene has not been rendered yet")
    return _safe_file(part, "video/mp4")


@app.get("/api/projects/{project_id}/audio/{name}")
def file_audio(project_id: str, name: str) -> FileResponse:
    _project_or_404(project_id)
    if not re.match(r"^[A-Za-z0-9_.-]+\.(wav|mp3|m4a)$", name):
        raise HTTPException(status_code=400, detail="Invalid audio name")
    audio_dir = (store.project_dir(project_id) / "audio").resolve()
    path = (audio_dir / name).resolve()
    if audio_dir not in path.parents:
        raise HTTPException(status_code=400, detail="Invalid audio path")
    return _safe_file(path, "audio/wav" if name.endswith(".wav") else "audio/mpeg")


@app.get("/api/projects/{project_id}/exports/{name}")
def file_export(project_id: str, name: str) -> FileResponse:
    _project_or_404(project_id)
    if not re.match(r"^[A-Za-z0-9_.-]+\.(mp4|json)$", name):
        raise HTTPException(status_code=400, detail="Invalid export name")
    exports_dir = (store.project_dir(project_id) / "exports").resolve()
    path = (exports_dir / name).resolve()
    if exports_dir not in path.parents:
        raise HTTPException(status_code=400, detail="Invalid export path")
    if name.endswith(".json"):
        return _safe_file(path, "application/json")
    return _safe_file(path, "video/mp4")


# --- Media library ----------------------------------------------------------------------


@app.get("/api/media")
def get_media(
    provider: Optional[str] = None,
    kind: Optional[str] = None,
    q: Optional[str] = None,
    downloaded: Optional[bool] = None,
    limit: int = Query(120, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    assets = store.media_library()
    terminal = q and q.strip().lower()
    filtered: list[dict[str, Any]] = []
    for asset in assets:
        if provider and provider != "all" and asset.get("provider") != provider:
            continue
        if kind and kind != "all" and asset.get("kind") != kind:
            continue
        if downloaded is not None and bool(asset.get("local_path")) != downloaded:
            continue
        if terminal:
            haystack = " ".join(
                [str(asset.get("title") or ""), str(asset.get("description") or ""), " ".join(asset.get("tags") or []), str(asset.get("provider") or "")]
            ).lower()
            if terminal not in haystack:
                continue
        filtered.append(asset)
    total = len(filtered)
    page = filtered[offset : offset + limit]
    return {
        "assets": [visuals.public_asset(asset) for asset in page],
        "total": total,
        "offset": offset,
        "limit": limit,
        "stats": store.media_stats(),
    }


@app.get("/api/media/stats")
def get_media_stats() -> dict[str, Any]:
    return store.media_stats()


@app.get("/api/media/{asset_id}/file")
def get_media_file(asset_id: str, thumb: int = 0) -> FileResponse:
    try:
        path, media_type = visuals.asset_file(asset_id, thumb=bool(thumb))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return _safe_file(path, media_type)


# --- Settings ------------------------------------------------------------------------------


def _sanitise_settings(patch: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    booleans = {"music_bed", "auto_approve", "intro", "outro", "visual_rerank"}
    for key, value in (patch or {}).items():
        if key not in store.DEFAULT_SETTINGS:
            continue
        if key in booleans:
            clean[key] = bool(value)
        elif key == "default_format":
            if value in {"reel", "short", "long"}:
                clean[key] = value
        elif key == "default_tone":
            if isinstance(value, str) and value.strip():
                clean[key] = value.strip()
        elif key == "voice_mode":
            if value in {"clone", "blend"}:
                clean[key] = value
        elif key == "transition":
            if value in {"fade", "slide"}:
                clean[key] = value
        elif key == "render_preset":
            if value in {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"}:
                clean[key] = value
        elif key == "render_crf":
            try:
                clean[key] = str(max(14, min(30, int(str(value)))))
            except (TypeError, ValueError):
                pass
        elif key == "target_lufs":
            try:
                clean[key] = max(-24.0, min(-10.0, float(value)))
            except (TypeError, ValueError):
                pass
        elif key == "target_duration":
            try:
                clean[key] = max(20, min(600, int(value)))
            except (TypeError, ValueError):
                pass
        elif key == "tts_speed":
            try:
                clean[key] = round(max(0.75, min(1.3, float(value))), 2)
            except (TypeError, ValueError):
                pass
        elif key == "visual_min_score":
            try:
                clean[key] = max(0, min(100, int(value)))
            except (TypeError, ValueError):
                pass
        elif key == "visual_max_alternatives":
            try:
                clean[key] = max(3, min(12, int(value)))
            except (TypeError, ValueError):
                pass
        elif key == "provider_order":
            if isinstance(value, list):
                order = [str(item).lower() for item in value if str(item).lower() in {"pixabay", "pexels", "local"}]
                if order:
                    # Keep every provider exactly once, preserving chosen priority.
                    clean[key] = list(dict.fromkeys(order)) + [p for p in ["pixabay", "pexels", "local"] if p not in order]
    return clean


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    return {
        "settings": store.load_settings(),
        "config": _config_public(),
        "defaults": store.DEFAULT_SETTINGS,
        "editable": sorted(store.DEFAULT_SETTINGS.keys()),
    }


@app.put("/api/settings")
def put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    patch = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
    clean = _sanitise_settings(patch)
    settings = store.save_settings(clean)
    return {"settings": settings, "updated": sorted(clean.keys())}


# --- Frontend (built React app) --------------------------------------------------------


if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend(full_path: str) -> Any:
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    index = WEB_DIST / "index.html"
    if not index.exists():
        return HTMLResponse(
            "<!doctype html><html><head><title>Silicon Sutra Studio</title></head><body style='font-family:system-ui;background:#060a13;color:#e8eeff;padding:48px'>"
            "<h1>Silicon Sutra Studio API is running</h1>"
            "<p>The studio frontend has not been built yet. Run <code>cd studio/web &amp;&amp; npm install &amp;&amp; npm run build</code>, "
            "or use the Vite dev server on port 5173.</p><p>API docs: <a style='color:#22d3ee' href='/api/docs'>/api/docs</a></p></body></html>"
        )
    candidate = (WEB_DIST / full_path).resolve()
    try:
        candidate.relative_to(WEB_DIST.resolve())
    except ValueError:
        candidate = index
    if full_path and candidate.is_file():
        return FileResponse(candidate, headers={"Cache-Control": "public, max-age=3600"})
    return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})


def main() -> None:
    import uvicorn

    host = "127.0.0.1"
    port = int(__import__("os").environ.get("STUDIO_PORT", "8000"))
    print(f"\n  Silicon Sutra Production Studio → http://{host}:{port}\n")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
