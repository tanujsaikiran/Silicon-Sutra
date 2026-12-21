"""Cinematic render engine: full-bleed media, motion, ASS captions, branded intro/outro,
ducked audio bed, assembly, timeline and thumbnail generation."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageEnhance, ImageOps

import audio_bed
import config
import voice as voice_module
from studio import captions, graphics, stickers, store, visuals
from studio.util import digest, probe, read_json, run, slug, word_count

TRANSITION_SECONDS = {
    "fade": 0.28,
    "dissolve": 0.32,
    "slide": 0.28,
    "smoothleft": 0.34,
    "smoothright": 0.34,
    "wipeleft": 0.30,
    "fadeblack": 0.42,
    "none": 0.0,
}
XFADE_MAP = {
    "fade": "fade",
    "dissolve": "dissolve",
    "slide": "slideleft",
    "smoothleft": "smoothleft",
    "smoothright": "smoothright",
    "wipeleft": "wipeleft",
    "fadeblack": "fadeblack",
}
_TRANSITION_CYCLE = ("slide", "smoothleft", "dissolve", "smoothright", "wipeleft")
INTRO_SECONDS = 2.4
CHAPTER_SECONDS = 1.6
OUTRO_SECONDS = 2.8
MUSIC_GAIN = 0.11
SFX_GAIN = 0.16


class RenderError(RuntimeError):
    pass


def _dimensions(project: dict[str, Any]) -> tuple[int, int, bool]:
    portrait = project.get("format") != "long"
    return (config.STUDIO_WIDTH, config.STUDIO_HEIGHT, True) if portrait else (1920, 1080, False)


def transition_plan(parts: list[dict[str, Any]], default: str) -> list[dict[str, Any]]:
    """Resolve each incoming scene's edit while avoiding repetitive adjacent joins."""
    fallback = default if default in TRANSITION_SECONDS else "fade"
    plan: list[dict[str, Any]] = []
    previous: str | None = None
    repeated = 0
    cycle_index = 0
    for part in parts[1:]:
        if part.get("kind") == "chapter":
            requested = "fadeblack"
            repeated = 0
        else:
            requested = str(part.get("transition") or fallback)
            if requested not in TRANSITION_SECONDS:
                requested = fallback
            if requested == "none":
                repeated = 0
            elif requested == previous:
                repeated += 1
                if (requested == "fade" and repeated >= 3) or requested != "fade":
                    for _ in range(len(_TRANSITION_CYCLE)):
                        candidate = _TRANSITION_CYCLE[cycle_index % len(_TRANSITION_CYCLE)]
                        cycle_index += 1
                        if candidate != previous:
                            requested = candidate
                            break
                    repeated = 0
            else:
                repeated = 1
        plan.append({"type": requested, "duration": TRANSITION_SECONDS[requested]})
        previous = requested
    return plan


def _filter_path(path: Path) -> str:
    text = str(path.resolve()).replace("\\", "/")
    text = text.replace(":", "\\:").replace("'", "\\'")
    return text


def _ensure_global_assets(fps: int) -> dict[str, Path]:
    folder = config.MEDIA / "design"
    folder.mkdir(parents=True, exist_ok=True)
    overlay = folder / "gradient_overlay.png"
    if not overlay.exists():
        graphics.make_gradient_overlay(overlay, config.STUDIO_WIDTH, config.STUDIO_HEIGHT)
    brand = folder / "brand_overlay.png"
    if not brand.exists():
        graphics.make_brand_overlay(brand, config.STUDIO_WIDTH, config.STUDIO_HEIGHT)
    # Landscape variants.
    overlay_l = folder / "gradient_overlay_landscape.png"
    if not overlay_l.exists():
        graphics.make_gradient_overlay(overlay_l, 1920, 1080)
    brand_l = folder / "brand_overlay_landscape.png"
    if not brand_l.exists():
        graphics.make_brand_overlay(brand_l, 1920, 1080)
    progress = folder / "progress_bar.png"
    if not progress.exists():
        bar = Image.new("RGBA", (config.STUDIO_WIDTH, 10), (0, 0, 0, 0))
        draw = ImageDraw.Draw(bar)
        draw.rectangle((0, 0, config.STUDIO_WIDTH, 10), fill=(34, 211, 238, 255))
        bar.save(progress)
    progress_l = folder / "progress_bar_landscape.png"
    if not progress_l.exists():
        bar = Image.new("RGBA", (1920, 10), (0, 0, 0, 0))
        draw = ImageDraw.Draw(bar)
        draw.rectangle((0, 0, 1920, 10), fill=(34, 211, 238, 255))
        bar.save(progress_l)
    return {
        "overlay": overlay,
        "brand": brand,
        "overlay_landscape": overlay_l,
        "brand_landscape": brand_l,
        "progress": progress,
        "progress_landscape": progress_l,
    }


def _motion_expr(motion: str, frames: int, portrait: bool) -> tuple[str, str, str]:
    frames = max(1, frames)
    ease = "(0.5-0.5*cos(PI*min(on/{n},1)))".format(n=frames)
    zoom_in = "min(1.02+0.06*{e},1.08)".format(e=ease)
    zoom_out = "max(1.08-0.06*{e},1.02)".format(e=ease)
    center_x = "iw/2-(iw/zoom/2)"
    center_y = "ih/2-(ih/zoom/2)"
    motion = motion or "slow_push"
    if motion == "slow_pull":
        return zoom_out, center_x, center_y
    if motion == "pan_left":
        return "1.04", "(iw-iw/zoom)*(1-{e})".format(e=ease), center_y
    if motion == "pan_right":
        return "1.04", "(iw-iw/zoom)*{e}".format(e=ease), center_y
    if motion == "tilt_up":
        return "1.04", center_x, "(ih-ih/zoom)*(1-{e})".format(e=ease)
    if motion == "tilt_down":
        return "1.04", center_x, "(ih-ih/zoom)*{e}".format(e=ease)
    if motion == "static":
        return "1.01", center_x, center_y
    return zoom_in, center_x, center_y


def _visual_input(asset_path: Path, kind: str) -> list[str]:
    if kind == "video":
        return ["-stream_loop", "-1", "-i", str(asset_path)]
    return ["-loop", "1", "-framerate", "30", "-i", str(asset_path)]


def _visual_chain(
    input_index: int,
    output_label: str,
    width: int,
    height: int,
    frames: int,
    motion: str,
) -> str:
    zoom, x_expr, y_expr = _motion_expr(motion, frames, height > width)
    return (
        f"[{input_index}:v]scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width * 2}:{height * 2},"
        f"zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':d=1:s={width}x{height}:fps=30,"
        f"normalize=blackpt=black:whitept=white:smoothing=30:independence=0.15:strength=0.28,"
        f"colorbalance=rs=-0.015:gs=-0.005:bs=0.024:rm=-0.005:bm=0.012,"
        f"eq=contrast=1.05:saturation=1.06:brightness=-0.008,"
        f"unsharp=5:5:0.42:5:5:0.0,"
        f"vignette=PI/5,setsar=1[{output_label}]"
    )


def _credit_lines(project: dict[str, Any], scene: dict[str, Any], asset: dict[str, Any] | None) -> tuple[str, str]:
    research = project.get("research") or {}
    sources = {source.get("id"): source for source in research.get("sources") or []}
    publishers: list[str] = []
    for ref in scene.get("source_refs") or []:
        source = sources.get(ref)
        if source and source.get("publisher"):
            publisher = str(source["publisher"]).replace("www.", "")
            if publisher not in publishers:
                publishers.append(publisher)
    if not publishers:
        for source in (research.get("sources") or [])[:1]:
            if source.get("publisher"):
                publishers.append(str(source["publisher"]).replace("www.", ""))
    source_line = f"SOURCE · {' / '.join(publishers)[:44]}" if publishers else ""
    if not asset:
        return source_line, ""
    provider = str(asset.get("provider") or "")
    attribution = asset.get("attribution") or {}
    if provider == "pixabay":
        visual_line = f"VISUAL · PIXABAY / {attribution.get('author', 'contributor')}"
    elif provider == "pexels":
        visual_line = f"VISUAL · PEXELS / {attribution.get('author', 'contributor')}"
    elif provider == "local":
        visual_line = f"VISUAL · LOCAL / {attribution.get('author', 'library')}"
    elif provider == "gemini":
        visual_line = "VISUAL · GEMINI AI ILLUSTRATION"
    else:
        visual_line = "VISUAL · SILICON SUTRA ORIGINAL GRAPHIC"
    return source_line, visual_line


def _editorial_lower_third(project: dict[str, Any], scene: dict[str, Any]) -> dict[str, str] | None:
    scene_text = " ".join(
        str(scene.get(key) or "")
        for key in ("narration", "visual_description", "caption", "primary_search_query")
    ).casefold()
    entity_types = ("product", "company", "person", "organization", "technology")
    for entity_type in entity_types:
        for entity in (project.get("research") or {}).get("entities") or []:
            if not isinstance(entity, dict) or str(entity.get("type") or "").lower() != entity_type:
                continue
            name = " ".join(str(entity.get("name") or "").split())
            if name and len(name) > 2 and name.casefold() in scene_text:
                return {"label": entity_type.replace("_", " "), "title": name[:64]}
    return None


def _save_voice(project_dir: Path, scene: dict[str, Any], result: Any) -> list[dict[str, Any]]:
    words = [
        {"start": round(float(item.start), 4), "end": round(float(item.end), 4), "word": str(item.word)}
        for item in result.words
    ]
    audio_path = Path(result.path)
    scene["voice"] = {
        "path": store.relative_path(audio_path),
        "duration": round(float(result.duration), 3),
        "engine": result.engine,
        "words": words,
    }
    return words


def _render_scene_part(
    project: dict[str, Any],
    scene: dict[str, Any],
    *,
    width: int,
    height: int,
    portrait: bool,
    fps: int,
    workdir: Path,
    parts_dir: Path,
    global_assets: dict[str, Path],
    index: int,
    total: int,
) -> dict[str, Any]:
    project_id = project["id"]
    project_dir = store.project_dir(project_id)
    scene_id = scene["scene_id"]

    # --- 1. Voice ---------------------------------------------------------
    narration = str(scene.get("narration") or "").strip()
    if not narration:
        raise RenderError(f"{scene_id}: narration is empty")
    audio_path = project_dir / "audio" / f"{scene_id}.wav"
    existing_voice = scene.get("voice") or {}
    existing_audio = store.project_file(project_id, existing_voice.get("path")) if existing_voice.get("path") else None
    existing_words = existing_voice.get("words") or []
    if (
        existing_audio is not None
        and existing_audio.exists()
        and float(existing_voice.get("duration") or 0.0) >= 0.4
        and existing_words
        and str(existing_voice.get("spoken_text") or narration) == narration
    ):
        # Reuse narration synthesized by the Voice Studio / earlier render pass.
        audio_path = existing_audio
        voice_duration = float(existing_voice["duration"])
        words = existing_words
        store.log(project_id, "render", f"{scene_id}: reusing synthesized narration ({voice_duration:.2f}s)")
    else:
        voice_settings = project.get("voice") or {}
        mode = str(voice_settings.get("mode") or store.load_settings().get("voice_mode") or config.VOICE_MODE)
        speed = float(voice_settings.get("speed") or store.load_settings().get("tts_speed") or config.TTS_SPEED)
        store.log(project_id, "voice", f"{scene_id}: synthesizing narration ({word_count(narration)} words)")
        result = voice_module.synth_scene(narration, audio_path, mode=mode, speed=speed)
        words = _save_voice(project_dir, scene, result)
        scene["voice"]["spoken_text"] = narration
        scene["voice"]["mode"] = mode
        scene["voice"]["speed"] = speed
        voice_duration = float(result.duration)
    if voice_duration < 0.4:
        raise RenderError(f"{scene_id}: synthesized voice is empty ({voice_duration:.2f}s)")
    duration = round((voice_duration + 0.42) * fps) / fps
    frames = max(1, int(round(duration * fps)))
    raw_metadata = scene.get("visual_metadata")
    sticker_metadata = stickers.build_metadata(
        raw_metadata if isinstance(raw_metadata, dict) else None,
        scene_id=scene_id,
        narration=narration,
        context=scene,
        topic=str(project.get("topic") or ""),
        narration_start=float(scene.get("start_time") or 0.0),
        narration_end=float(scene.get("end_time") or duration),
    )
    sticker_metadata.entrance_time = min(
        max(0.0, sticker_metadata.entrance_time),
        max(0.0, duration - 0.1),
    )
    sticker_metadata.exit_time = min(
        duration,
        max(sticker_metadata.entrance_time + 0.1, sticker_metadata.exit_time),
    )
    sticker_metadata.animation_duration = min(
        sticker_metadata.animation_duration,
        max(0.1, sticker_metadata.exit_time - sticker_metadata.entrance_time),
    )
    scene["visual_metadata"] = (
        sticker_metadata.model_dump()
        if hasattr(sticker_metadata, "model_dump")
        else sticker_metadata.dict()
    )
    sticker_pattern, sticker_cache_key = _ensure_sticker_frames(
        sticker_metadata,
        width=width,
        height=height,
        fps=fps,
        duration=duration,
    )

    # --- 2. Visual --------------------------------------------------------
    visual = scene.get("visual") or {}
    asset = visual.get("selected")
    if not isinstance(asset, dict):
        store.log(project_id, "visuals", f"{scene_id}: no selected asset; searching now", "warn")
        result_visual = visuals.search_scene(project, scene)
        visual = result_visual
        scene["visual"] = visual
        asset = visual.get("selected")
    if not isinstance(asset, dict):
        asset = visuals.fallback_asset(project, scene)
        visual["selected"] = asset
        scene["visual"] = visual
    asset_path = visuals.ensure_local(asset)
    if not asset_path:
        store.log(project_id, "visuals", f"{scene_id}: selected asset could not be downloaded; using graphic", "warn")
        asset = visuals.fallback_asset(project, scene)
        visual["selected"] = asset
        scene["visual"] = visual
        asset_path = visuals.ensure_local(asset)
    if not asset_path:
        raise RenderError(f"{scene_id}: no usable visual asset")
    asset_kind = "video" if asset.get("kind") == "video" else "image"
    # Render animated motion clips for original chart/map/diagram scenes.
    visual_type = str(scene.get("visual_type") or "")
    if asset.get("kind") == "graphic" and asset.get("provider") == "silicon_sutra" and visual_type in {"chart", "map", "motion_graphic"}:
        anim_sig = digest(f"{scene_id}|{visual_type}|{width}x{height}|{duration:.2f}|anim-v1", 10)
        anim_clip = parts_dir / f"anim_{scene_id}_{anim_sig}.mp4"
        if not anim_clip.exists():
            anim_dir = workdir / f"anim_{scene_id}"
            if anim_dir.exists():
                shutil.rmtree(anim_dir)
            anim_duration = min(duration, 4.2)
            if visual_type == "chart":
                anim_frames = graphics.make_chart_frames(scene, anim_dir, width=width, height=height, fps=fps, duration=anim_duration)
            elif visual_type == "map":
                anim_frames = graphics.make_map_frames(scene, anim_dir, width=width, height=height, fps=fps, duration=anim_duration)
            else:
                anim_frames = graphics.make_diagram_frames(scene, anim_dir, width=width, height=height, fps=fps, duration=anim_duration)
            if anim_frames:
                _encode_frame_sequence(anim_frames, anim_dir, anim_clip, fps=fps, width=width, height=height)
            shutil.rmtree(anim_dir, ignore_errors=True)
        if anim_clip.exists():
            asset_path = anim_clip
            asset_kind = "video"
    asset = visuals.refresh_asset(asset)
    store.upsert_asset(asset)

    # Split screen: pair the selected asset with the first distinct alternative.
    split_second_path: Path | None = None
    split_second_asset: dict[str, Any] | None = None
    if str(scene.get("visual_type")) == "split_screen":
        for candidate in visual.get("alternatives") or []:
            if candidate.get("asset_id") == asset.get("asset_id"):
                continue
            if candidate.get("kind") == "graphic" and candidate.get("provider") == "silicon_sutra":
                continue
            try:
                path = visuals.ensure_local(candidate)
            except Exception:
                continue
            if path:
                split_second_path = path
                split_second_asset = candidate
                break

    # --- 3. Captions / headline ------------------------------------------
    source_line, visual_line = _credit_lines(project, scene, asset)
    ass_path = workdir / f"s{index:03d}.ass"
    caption_scene = {
        **scene,
        "editorial_lower_third": None if scene.get("visual_type") in {"chart", "map"} else _editorial_lower_third(project, scene),
    }
    layout = captions.build_scene_ass(
        caption_scene,
        words,
        path=ass_path,
        width=width,
        height=height,
        duration=duration,
        portrait=portrait,
        index=index,
        total=total,
        channel=config.CHANNEL_NAME,
        source_line=source_line,
        visual_line=visual_line,
    )

    # --- 4. FFmpeg composition -------------------------------------------
    overlay = global_assets["overlay" if portrait else "overlay_landscape"]
    brand = global_assets["brand" if portrait else "brand_landscape"]
    part = parts_dir / f"s{index:03d}.mp4"

    inputs: list[str] = []
    filters: list[str] = []
    if split_second_path is not None and split_second_asset:
        second_kind = "video" if split_second_asset.get("kind") == "video" else "image"
        half_h = height // 2
        inputs += _visual_input(asset_path, asset_kind)
        inputs += _visual_input(split_second_path, second_kind)
        inputs += ["-i", str(audio_path)]
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(overlay)]
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(brand)]
        filters.append(_visual_chain(0, "top", width, half_h, frames, "slow_push"))
        filters.append(_visual_chain(1, "bottom", width, half_h, frames, "slow_pull"))
        filters.append(
            f"[top][bottom]vstack=inputs=2,"
            f"drawbox=x=0:y={half_h - 3}:w={width}:h=6:color=0xFFD426@0.95:t=fill,"
            f"setsar=1[bg]"
        )
        # Indices: 0=visual A, 1=visual B, 2=audio, 3=overlay, 4=brand
        audio_idx, overlay_idx, brand_idx = 2, 3, 4
    else:
        inputs += _visual_input(asset_path, asset_kind)
        inputs += ["-i", str(audio_path)]
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(overlay)]
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(brand)]
        motion = str(scene.get("camera_motion") or "slow_push")
        filters.append(_visual_chain(0, "bg", width, height, frames, motion))
        audio_idx, overlay_idx, brand_idx = 1, 2, 3

    sticker_input_idx: int | None = None
    if sticker_pattern is not None:
        sticker_input_idx = brand_idx + 1
        inputs += ["-framerate", str(fps), "-i", str(sticker_pattern)]

    filters.append(
        f"[{audio_idx}:a]highpass=f=70,lowpass=f=14500,"
        f"equalizer=f=220:t=q:w=1:g=-1.0,equalizer=f=3400:t=q:w=1:g=1.8,"
        f"acompressor=threshold=-20dB:ratio=2.6:attack=6:release=80,"
        f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"afade=t=in:st=0:d=0.04,apad,atrim=0:{duration:.4f},"
        f"afade=t=out:st={max(0.0, duration - 0.18):.4f}:d=0.18[a]"
    )
    filters.append(f"[bg][{overlay_idx}:v]overlay=0:0:shortest=1[graded]")
    filters.append(f"[graded][{brand_idx}:v]overlay=0:0:shortest=1[branded]")
    caption_background = "branded"
    if sticker_input_idx is not None:
        sticker_size = max(96, int(min(width, height) * 0.28 * sticker_metadata.scale))
        sticker_x, sticker_y = stickers.position_expressions(
            sticker_metadata.screen_position,
            landscape=not portrait,
        )
        sticker_start = max(0.0, min(duration, sticker_metadata.entrance_time))
        sticker_end = max(sticker_start, min(duration, sticker_metadata.exit_time))
        filters.append(
            f"[{sticker_input_idx}:v]format=rgba,scale={sticker_size}:{sticker_size}:flags=lanczos[sticker]"
        )
        filters.append(
            f"[branded][sticker]overlay=x='{sticker_x}':y='{sticker_y}':"
            f"eof_action=pass:shortest=0:format=auto:"
            f"enable='between(t,{sticker_start:.4f},{sticker_end:.4f})'[stickered]"
        )
        caption_background = "stickered"
    filters.append(
        f"[{caption_background}]subtitles=filename='{_filter_path(ass_path)}':fontsdir='{_filter_path(config.STUDIO_FONTS)}',"
        f"format=yuv420p[v]"
    )

    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[v]", "-map", "[a]",
        "-t", f"{duration:.4f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", config.STUDIO_PRESET, "-crf", str(config.STUDIO_CRF),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        str(part),
    ]
    try:
        run(command, timeout=900)
    except Exception as exc:
        # If libass/fonts fail, retry without the subtitles filter so a render still completes.
        store.log(project_id, "render", f"{scene_id}: ffmpeg failed, retrying without subtitle burn-in: {exc}", "warn")
        filters = [f for f in filters if "subtitles=" not in f]
        filters.append(f"[{caption_background}]format=yuv420p[v]")
        command[command.index("-filter_complex") + 1] = ";".join(filters)
        run(command, timeout=900)
        layout["overflow"] = True
        layout["subtitle_fallback"] = True

    scene["render"] = {
        "part": part.relative_to(project_dir).as_posix(),
        "duration": round(duration, 3),
        "audio_duration": round(voice_duration, 3),
        "caption_overflow": bool(layout.get("overflow")),
        "caption_lines": layout.get("caption_lines", 0),
        "caption_font_sizes": layout.get("caption_font_sizes", []),
        "caption_events": layout.get("caption_events", 0),
        "caption_y": layout.get("caption_y"),
        "headline_size": layout.get("headline_size"),
        "subtitle_fallback": bool(layout.get("subtitle_fallback")),
        "asset_id": asset.get("asset_id"),
        "asset_provider": asset.get("provider"),
        "attribution": asset.get("attribution"),
        "source_line": source_line,
        "visual_line": visual_line,
        "sticker_id": sticker_metadata.sticker_id,
        "sticker_category": sticker_metadata.sticker_category,
        "sticker_sequence": sticker_metadata.sequence_id,
        "sticker_position": sticker_metadata.screen_position,
        "sticker_visible": bool(sticker_pattern),
        "sticker_cache_key": sticker_cache_key,
        "width": width,
        "height": height,
        "rendered_at": time.time(),
    }
    scene["qa"] = {"status": "pending", "issues": []}
    store.log(
        project_id,
        "render",
        f"{scene_id}: scene rendered ({duration:.2f}s, asset {asset.get('asset_id')}, overflow={layout.get('overflow')})",
    )
    return scene["render"]


def _encode_frame_sequence(frames: list[Path], folder: Path, output: Path, *, fps: int, width: int, height: int) -> Path:
    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", str(fps), "-i", str(folder / "f%04d.png"),
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", f"{len(frames) / fps:.4f}",
        "-c:v", "libx264", "-preset", config.STUDIO_PRESET, "-crf", str(config.STUDIO_CRF),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-shortest", "-movflags", "+faststart", str(output),
    ]
    run(command, timeout=300)
    return output


def _ensure_sticker_frames(
    metadata: stickers.VisualMetadata,
    *,
    width: int,
    height: int,
    fps: int,
    duration: float,
) -> tuple[Path | None, str | None]:
    if not metadata.enabled or metadata.sticker_id == "none":
        return None, None
    start = max(0.0, min(duration, metadata.entrance_time))
    end = max(start, min(duration, metadata.exit_time))
    if end <= start:
        return None, None
    size = max(96, int(min(width, height) * 0.28 * metadata.scale))
    signature = stickers.frame_sequence_signature(
        metadata, width=width, height=height, fps=fps, duration=duration
    )
    folder = config.MEDIA / "sticker-cache" / signature
    folder.mkdir(parents=True, exist_ok=True)
    frame_count = max(1, int(math.ceil(end * fps)) + 1)
    frame_paths = [folder / f"f{index:04d}.png" for index in range(frame_count)]
    if not all(path.is_file() for path in frame_paths):
        blank = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        fade_start = max(start, end - metadata.animation_duration)
        for index, frame_path in enumerate(frame_paths):
            if frame_path.is_file():
                continue
            moment = index / fps
            if not stickers.visible_at(metadata, moment, duration):
                frame = blank
            else:
                elapsed = max(0.0, moment - start)
                animation_type = metadata.animation_type
                if animation_type == "fade_out":
                    if moment < fade_start:
                        animation_type = "none"
                    else:
                        elapsed = max(0.0, moment - fade_start)
                frame = stickers.render_sticker_frame(
                    metadata.sticker_id,
                    animation_type,
                    int(round(elapsed * 1000)),
                    int(round(metadata.animation_duration * 1000)),
                    size,
                    metadata.optional_label,
                    metadata.sequence_id,
                )
            frame.save(frame_path, format="PNG", compress_level=1)
    return folder / "f%04d.png", signature


def _ensure_brand_clips(project: dict[str, Any], parts_dir: Path, workdir: Path, width: int, height: int, fps: int, portrait: bool) -> dict[str, Any]:
    settings = store.load_settings()
    channel = config.CHANNEL_NAME
    clips: dict[str, Any] = {}
    if settings.get("intro", config.STUDIO_INTRO):
        signature = digest(f"{project.get('topic')}|{channel}|{width}x{height}|intro-v2", 12)
        output = parts_dir / f"intro_{signature}.mp4"
        if not output.exists():
            folder = workdir / "intro_frames"
            if folder.exists():
                shutil.rmtree(folder)
            frames = graphics.make_intro_frames(
                folder, str(project.get("topic") or "Tech intelligence"),
                width=width, height=height, fps=fps, duration=INTRO_SECONDS, channel=channel,
            )
            _encode_frame_sequence(frames, folder, output, fps=fps, width=width, height=height)
            shutil.rmtree(folder, ignore_errors=True)
        clips["intro"] = {"path": output, "duration": INTRO_SECONDS}
    if settings.get("outro", config.STUDIO_OUTRO):
        signature = digest(f"{channel}|{width}x{height}|outro-v2", 12)
        output = parts_dir / f"outro_{signature}.mp4"
        if not output.exists():
            folder = workdir / "outro_frames"
            if folder.exists():
                shutil.rmtree(folder)
            frames = graphics.make_outro_frames(
                folder, width=width, height=height, fps=fps, duration=OUTRO_SECONDS, channel=channel,
            )
            _encode_frame_sequence(frames, folder, output, fps=fps, width=width, height=height)
            shutil.rmtree(folder, ignore_errors=True)
        clips["outro"] = {"path": output, "duration": OUTRO_SECONDS}
    return clips


def _assemble(
    parts: list[dict[str, Any]],
    *,
    output: Path,
    transition: str,
    fps: int,
    width: int,
    height: int,
    music: Path | None,
    sfx: Path | None,
    progress_png: Path,
    total_duration: float,
    transitions: list[dict[str, Any]] | None = None,
) -> None:
    count = len(parts)
    if count == 0:
        raise RenderError("Nothing to assemble")
    transition = transition if transition in TRANSITION_SECONDS else "fade"
    join_plan = transitions or [
        {"type": transition, "duration": TRANSITION_SECONDS[transition]}
        for _ in range(max(0, count - 1))
    ]
    inputs: list[str] = []
    for part in parts:
        inputs += ["-i", str(part["path"])]
    music_index = None
    sfx_index = None
    next_input = len(parts)
    if music is not None:
        music_index = next_input
        next_input += 1
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    if sfx is not None:
        sfx_index = next_input
        next_input += 1
        inputs += ["-stream_loop", "-1", "-i", str(sfx)]
    progress_index = next_input
    inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(progress_png)]

    filters: list[str] = []
    for index in range(count):
        filters.append(f"[{index}:v]settb=AVTB,fps={fps},setsar=1,format=yuv420p[nv{index}]")
        filters.append(f"[{index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[na{index}]")

    cumulative = parts[0]["duration"]
    elapsed_transitions = 0.0
    prev_v = "nv0"
    prev_a = "na0"
    for index in range(1, count):
        join = join_plan[index - 1] if index - 1 < len(join_plan) else {"type": transition, "duration": TRANSITION_SECONDS[transition]}
        join_type = join["type"] if join.get("type") in TRANSITION_SECONDS else transition
        join_seconds = float(join.get("duration", TRANSITION_SECONDS[join_type]))
        offset = max(0.0, cumulative - elapsed_transitions - join_seconds)
        if join_seconds > 0:
            xfade_name = XFADE_MAP.get(join_type, "fade")
            filters.append(
                f"[{prev_v}][nv{index}]xfade=transition={xfade_name}:duration={join_seconds}:offset={offset:.3f}[v{index}]"
            )
            filters.append(f"[{prev_a}][na{index}]acrossfade=d={join_seconds}:c1=tri:c2=tri[a{index}]")
            prev_v, prev_a = f"v{index}", f"a{index}"
        else:
            filters.append(f"[{prev_v}][nv{index}]concat=n=2:v=1:a=0[v{index}]")
            filters.append(f"[{prev_a}][na{index}]concat=n=2:v=0:a=1[a{index}]")
            prev_v, prev_a = f"v{index}", f"a{index}"
        cumulative += parts[index]["duration"]
        elapsed_transitions += join_seconds

    video_tail = (
        f"[{prev_v}]fps={fps},format=yuv420p,"
        f"fade=t=in:st=0:d=0.30,fade=t=out:st={max(0.0, total_duration - 0.45):.3f}:d=0.45[basev]"
    )
    filters.append(video_tail)
    filters.append(
        f"[basev][{progress_index}:v]overlay=x='-W+W*min(1,t/{total_duration:.3f})':y=H-10:shortest=1[vout]"
    )

    lufs = config.TARGET_LUFS or "-14"
    if music_index is not None and sfx_index is not None:
        filters.append(f"[{prev_a}]asplit=2[vsc][vmain]")
        filters.append(
            f"[{music_index}:a]highpass=f=85,volume={MUSIC_GAIN},aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[music]"
        )
        filters.append(
            f"[{sfx_index}:a]highpass=f=90,volume={SFX_GAIN},aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[sfx]"
        )
        filters.append(
            "[music][vsc]sidechaincompress=threshold=0.04:ratio=6:attack=16:release=340[duck]"
        )
        filters.append("[vmain][duck][sfx]amix=inputs=3:duration=first:normalize=0[mix]")
        filters.append(
            f"[mix]apad,atrim=0:{total_duration:.3f},"
            f"afade=t=out:st={max(0.0, total_duration - 0.55):.3f}:d=0.55,"
            f"loudnorm=I={lufs}:TP=-1.0:LRA=9,"
            f"aresample=48000,alimiter=limit=0.95[aout]"
        )
    else:
        filters.append(
            f"[{prev_a}]apad,atrim=0:{total_duration:.3f},"
            f"afade=t=out:st={max(0.0, total_duration - 0.55):.3f}:d=0.55,"
            f"loudnorm=I={lufs}:TP=-1.0:LRA=9,"
            f"aresample=48000,alimiter=limit=0.95[aout]"
        )

    command = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{total_duration:.3f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", config.STUDIO_PRESET, "-crf", str(config.STUDIO_CRF),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(output),
    ]
    run(command, timeout=1800)


def _make_thumbnail(final: Path, project: dict[str, Any], output: Path, portrait: bool, *, seek_seconds: float = 3.0) -> None:
    width, height = (1080, 1920) if portrait else (1280, 720)
    tmp_frame = output.parent / "thumb_frame.jpg"
    try:
        run(
            [
                "ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.5, seek_seconds):.2f}", "-i", str(final),
                "-frames:v", "1", "-q:v", "2", str(tmp_frame),
            ],
            timeout=60,
        )
        with Image.open(tmp_frame) as frame:
            image = ImageOps.fit(frame.convert("RGB"), (width, height), Image.Resampling.LANCZOS)
            image = ImageEnhance.Brightness(image).enhance(0.55)
            image = ImageEnhance.Color(image).enhance(1.05)
    except Exception:
        image = Image.new("RGB", (width, height), (6, 10, 19))
    image = image.convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    # Vertical scrim.
    for y in range(height):
        top = max(0.0, 1.0 - y / (height * 0.45))
        bottom = max(0.0, (y - height * 0.45) / (height * 0.55))
        alpha = int(200 * min(1.0, top * 0.9 + bottom))
        if alpha:
            draw.line((0, y, width, y), fill=(4, 8, 16, alpha))
    image = Image.alpha_composite(image, overlay)
    draw = ImageDraw.Draw(image)
    graphics._brand(draw, 56, 56, 32 if portrait else 28)
    draw.line((56, 116, width - 56, 116), fill=(140, 175, 230, 40), width=1)
    title = str((project.get("script") or {}).get("title") or project.get("topic") or "Tech Brief")
    title_font = graphics.load_font("heavy", 92 if portrait else 64)
    lines = graphics.wrap(draw, title, title_font, width - 120)[:4]
    y = int(height * 0.24) if portrait else 180
    line_height = int((92 if portrait else 64) * 1.12)
    for index, line in enumerate(lines):
        if index == len(lines) - 1:
            bbox = draw.textbbox((60, y), line, font=title_font)
            draw.rounded_rectangle((bbox[0] - 10, bbox[1] - 4, bbox[2] + 10, bbox[3] + 8), radius=10, fill=(255, 212, 38, 255))
            draw.text((60, y), line, font=title_font, fill=(9, 13, 24, 255))
        else:
            draw.text((60, y), line, font=title_font, fill=(240, 245, 255, 255))
        y += line_height
    draw.rounded_rectangle((60, height - 160, 300, height - 150), radius=5, fill=(34, 211, 238, 255))
    draw.text((60, height - 128), "TECH INTELLIGENCE", font=graphics.load_font("mono", 22), fill=(142, 160, 196, 255))
    output.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(output, quality=93)
    tmp_frame.unlink(missing_ok=True)


def _build_audio_bed(
    total: float,
    boundaries: list[float],
    workdir: Path,
    *,
    chapter_times: list[float] | None = None,
    chart_times: list[float] | None = None,
) -> tuple[Path | None, Path | None]:
    settings = store.load_settings()
    if not settings.get("music_bed", config.MUSIC_BED) or total <= 6:
        return None, None
    music = workdir / "music.wav"
    sfx = workdir / "sfx.wav"
    audio_bed.build_music(music, total)
    audio_bed.build_sfx(sfx, total, boundaries, chapter_times=chapter_times, chart_times=chart_times)
    return music, sfx


def render_project(
    project: dict[str, Any],
    *,
    only_scene_ids: list[str] | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    project_id = project["id"]
    scenes = project.get("scenes") or []
    if not scenes:
        raise RenderError("Generate a script and visuals before rendering")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RenderError("FFmpeg and ffprobe must be installed and available on PATH")
    width, height, portrait = _dimensions(project)
    fps = config.STUDIO_FPS
    project_dir = store.project_dir(project_id)
    render_dir = project_dir / "render"
    parts_dir = render_dir / "parts"
    workdir = render_dir / "work"
    for folder in (render_dir, parts_dir, workdir):
        folder.mkdir(parents=True, exist_ok=True)
    global_assets = _ensure_global_assets(fps)

    target_set = set(only_scene_ids or [])
    total = len(scenes)

    def report(pct: int, message: str) -> None:
        store.set_stage(project_id, "render", pct, message, status="rendering")
        if progress:
            progress(pct, message)

    store.update_project(
        project_id,
        lambda item: item.update({"status": "rendering", "error": None, "qa": None}),
    )
    store.log(project_id, "render", f"Render started ({total} scenes, {width}x{height}@{fps})")

    # 1. Scenes
    for index, scene in enumerate(scenes):
        scene_id = scene.get("scene_id") or f"s{index + 1}"
        scene["scene_id"] = scene_id
        existing = scene.get("render") or {}
        existing_path = store.project_file(project_id, existing.get("part")) if existing.get("part") else None
        if existing_path is not None and existing_path.exists() and existing_path.is_relative_to(project_dir):
            existing["part"] = existing_path.relative_to(project_dir).as_posix()
        reuse = bool(
            target_set
            and scene_id not in target_set
            and existing_path is not None
            and existing_path.exists()
            and scene.get("voice")
        )
        if reuse:
            scene["qa"] = {"status": "pending", "issues": []}
            store.log(project_id, "render", f"{scene_id}: reusing existing scene render")
            continue
        report(int(5 + 65 * index / total), f"Rendering scene {index + 1}/{total}")
        _render_scene_part(
            project, scene, width=width, height=height, portrait=portrait, fps=fps,
            workdir=workdir, parts_dir=parts_dir, global_assets=global_assets,
            index=index, total=total,
        )
        store.update_project(project_id, lambda item, s=list(scenes): item.update({"scenes": s}))

    # 2. Intro / outro
    report(72, "Building branded intro and outro")
    clips = _ensure_brand_clips(project, parts_dir, workdir, width, height, fps, portrait)

    def _ensure_chapter_clip(title: str, chapter_idx: int) -> dict[str, Any]:
        sig = digest(f"{title}|{chapter_idx}|{width}x{height}|ch-v1", 12)
        output = parts_dir / f"chapter_{sig}.mp4"
        if not output.exists():
            folder = workdir / f"chapter_{sig}"
            if folder.exists():
                shutil.rmtree(folder)
            frames = graphics.make_chapter_frames(
                folder, title, chapter_index=chapter_idx,
                width=width, height=height, fps=fps, duration=CHAPTER_SECONDS,
                channel=config.CHANNEL_NAME,
            )
            _encode_frame_sequence(frames, folder, output, fps=fps, width=width, height=height)
            shutil.rmtree(folder, ignore_errors=True)
        return {"path": output, "duration": CHAPTER_SECONDS}

    # 3. Timeline + assembly parts
    sequence: list[dict[str, Any]] = []
    if clips.get("intro"):
        sequence.append({"kind": "intro", "scene_id": None, "path": clips["intro"]["path"], "duration": clips["intro"]["duration"]})
    last_chapter: str | None = None
    chapter_counter = 0
    for scene in scenes:
        part_rel = (scene.get("render") or {}).get("part")
        if not part_rel:
            raise RenderError(f"Missing rendered part for {scene.get('scene_id')}")
        part = project_dir / part_rel
        if not part.exists():
            raise RenderError(f"Rendered part missing on disk: {part_rel}")
        chapter_name = str(scene.get("chapter") or "").strip()
        if chapter_name and chapter_name.lower() != (last_chapter or "").lower() and len(scenes) >= 6:
            chapter_counter += 1
            if chapter_counter > 1:
                ch_clip = _ensure_chapter_clip(chapter_name, chapter_counter)
                sequence.append(
                    {
                        "kind": "chapter",
                        "scene_id": None,
                        "path": ch_clip["path"],
                        "duration": ch_clip["duration"],
                        "label": chapter_name,
                        "transition": "fadeblack",
                    }
                )
            last_chapter = chapter_name
        sequence.append(
            {
                "kind": "scene",
                "scene_id": scene["scene_id"],
                "path": part,
                "duration": float(scene["render"]["duration"]),
                "transition": scene.get("transition"),
                "visual_type": scene.get("visual_type"),
            }
        )
    if clips.get("outro"):
        sequence.append({"kind": "outro", "scene_id": None, "path": clips["outro"]["path"], "duration": clips["outro"]["duration"]})

    transition = str(store.load_settings().get("transition") or config.STUDIO_TRANSITION)
    transitions = transition_plan(sequence, transition)
    total_transition_seconds = sum(float(item["duration"]) for item in transitions)
    transition_seconds = TRANSITION_SECONDS.get(transition, 0.28)
    total_duration = sum(item["duration"] for item in sequence) - total_transition_seconds
    total_duration = round(total_duration, 3)

    # Timeline (informational, stored for the UI).
    cursor = 0.0
    timeline_scenes: list[dict[str, Any]] = []
    boundaries: list[float] = []
    video_track: list[dict[str, Any]] = []
    audio_track: list[dict[str, Any]] = []
    intro_meta = None
    outro_meta = None
    captions_by_id = {scene.get("scene_id"): scene.get("caption") for scene in scenes}
    for position, item in enumerate(sequence):
        join = transitions[position - 1] if position else {"type": "none", "duration": 0.0}
        join_duration = float(join["duration"])
        start = max(0.0, cursor - join_duration) if position else 0.0
        end = start + item["duration"]
        kind = item["kind"]
        label = item.get("label") or captions_by_id.get(item.get("scene_id")) or ("Intro" if kind == "intro" else "Outro" if kind == "outro" else "Chapter" if kind == "chapter" else f"Scene {position}")
        if kind == "intro":
            intro_meta = {"start": round(start, 3), "end": round(end, 3), "duration": round(item["duration"], 3)}
        elif kind == "outro":
            outro_meta = {"start": round(start, 3), "end": round(end, 3), "duration": round(item["duration"], 3)}
        else:
            timeline_scenes.append(
                {
                    "scene_id": item["scene_id"],
                    "kind": "scene",
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "duration": round(item["duration"], 3),
                    "label": label,
                    "caption": label,
                    "voiced": True,
                }
            )
            boundaries.append(round(start, 3))
        video_track.append(
            {
                "kind": kind,
                "scene_id": item.get("scene_id"),
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(item["duration"], 3),
                "label": label,
                "transition_in": join["type"],
            }
        )
        audio_track.append(
            {
                "kind": "voice",
                "scene_id": item.get("scene_id"),
                "start": round(start, 3),
                "end": round(end, 3),
                "duration": round(item["duration"], 3),
                "label": label,
            }
        )
        cursor = end

    timeline = {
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
    }
    actual_scene_times = {
        item["scene_id"]: item
        for item in timeline_scenes
        if item.get("scene_id")
    }
    for scene in scenes:
        timing = actual_scene_times.get(scene.get("scene_id"))
        if not timing:
            continue
        scene["start_time"] = timing["start"]
        scene["end_time"] = timing["end"]
        metadata = scene.get("visual_metadata")
        if isinstance(metadata, dict):
            metadata["narration_start"] = timing["start"]
            metadata["narration_end"] = timing["end"]
    store.update_project(project_id, lambda item: item.update({"timeline": timeline, "scenes": scenes}))

    # 4. Audio bed + final assembly
    report(78, "Mixing audio bed and assembling")
    chapter_times = [
        round(float(item["start"]), 3)
        for item in video_track
        if item.get("kind") == "chapter"
    ]
    chart_scene_ids = {
        scene.get("scene_id")
        for scene in scenes
        if scene.get("visual_type") in {"chart", "map", "motion_graphic"}
    }
    chart_times = [
        round(float(item["start"]) + 0.18, 3)
        for item in timeline_scenes
        if item.get("scene_id") in chart_scene_ids
    ]
    music, sfx = _build_audio_bed(
        total_duration,
        boundaries[1:],
        workdir,
        chapter_times=chapter_times,
        chart_times=chart_times,
    )
    final = render_dir / "final.mp4"
    progress_png = global_assets["progress" if portrait else "progress_landscape"]
    _assemble(
        sequence,
        output=final,
        transition=transition,
        fps=fps,
        width=width,
        height=height,
        music=music,
        sfx=sfx,
        progress_png=progress_png,
        total_duration=total_duration,
        transitions=transitions,
    )

    # 5. Thumbnail
    report(94, "Creating thumbnail")
    thumb = render_dir / "thumb.jpg"
    first_scene_seek = (timeline_scenes[0]["start"] + 1.0) if timeline_scenes else 3.0
    _make_thumbnail(final, project, thumb, portrait, seek_seconds=first_scene_seek)

    info = probe(final)
    actual_duration = round(float(info["duration"]), 3)
    render_meta = {
        "path": store.relative_path(final),
        "video_url": f"/api/projects/{project_id}/file/video",
        "thumbnail": store.relative_path(thumb),
        "thumbnail_url": f"/api/projects/{project_id}/file/thumb",
        "duration": actual_duration,
        "expected_duration": total_duration,
        "width": info["width"] or width,
        "height": info["height"] or height,
        "fps": info["fps"] or fps,
        "size": info["size"],
        "status": "done",
        "rendered_at": time.time(),
        "voice_engine": (scenes[0].get("voice") or {}).get("engine") if scenes else None,
        "audio_mix": {
            "music_enabled": music is not None,
            "music_gain": MUSIC_GAIN if music is not None else 0.0,
            "duck_ratio": 5.0 if music is not None else 0.0,
            "limiter_peak": 0.95,
        },
    }
    store.update_project(
        project_id,
        lambda item: item.update(
            {
                "render": render_meta,
                "timeline": timeline,
                "scenes": scenes,
                "status": "qa_pending",
                "timeline_ready": True,
            }
        ),
    )
    store.log(
        project_id,
        "render",
        f"Render complete: {actual_duration:.2f}s, {render_meta['width']}x{render_meta['height']}, {render_meta['size'] / 1e6:.1f} MB",
    )
    if progress:
        progress(100, "Render complete")
    return render_meta
