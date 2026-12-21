"""Automated quality gate for rendered projects.

Checks: missing / irrelevant / duplicate visuals, low resolution, missing
attribution, rendered parts, aspect ratio, frame rate, A/V drift, subtitle
overflow, black frames, audio presence / silence, loudness and duration.
Issues carry a scene id where possible so only failed scenes are regenerated.
"""

from __future__ import annotations

import math
import re
import subprocess
import time
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from studio import stickers, store
from studio.util import now_iso, probe

FAIL = "fail"
WARN = "warn"
MAX_CREATIVE_SCENE_SECONDS = 12.0


def _issue(
    check: str,
    code: str,
    severity: str,
    message: str,
    scene_id: str | None = None,
) -> dict[str, Any]:
    return {
        "check": check,
        "code": code,
        "severity": severity,
        "message": message,
        "scene_id": scene_id,
    }


def _status(issues: list[dict[str, Any]]) -> str:
    if any(item["severity"] == FAIL for item in issues):
        return FAIL
    if issues:
        return WARN
    return "pass"


def _run_capture(command: list[str], timeout: int = 300) -> tuple[int, str, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout, result.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _black_segments(final: Path) -> tuple[list[dict[str, float]], str]:
    code, _, stderr = _run_capture(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(final),
            "-vf", "blackdetect=d=0.35:pix_th=0.10", "-an", "-f", "null", "-",
        ],
        timeout=300,
    )
    if code != 0:
        return [], f"blackdetect failed: {stderr[-200:]}"
    segments: list[dict[str, float]] = []
    for match in re.finditer(
        r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)",
        stderr,
    ):
        segments.append(
            {
                "start": float(match.group(1)),
                "end": float(match.group(2)),
                "duration": float(match.group(3)),
            }
        )
    return segments, ""


def _freeze_segments(final: Path) -> tuple[list[dict[str, float]], str]:
    code, _, stderr = _run_capture(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(final),
            "-vf", "freezedetect=n=-50dB:d=2.5", "-an", "-f", "null", "-",
        ],
        timeout=300,
    )
    if code != 0:
        return [], f"freezedetect failed: {stderr[-200:]}"
    segments: list[dict[str, float]] = []
    start_values = [
        float(value) for value in re.findall(r"freeze_start:\s*([0-9.]+)", stderr)
    ]
    end_values = [
        float(value) for value in re.findall(r"freeze_end:\s*([0-9.]+)", stderr)
    ]
    durations = [
        float(value) for value in re.findall(r"freeze_duration:\s*([0-9.]+)", stderr)
    ]
    for start, end, duration in zip(start_values, end_values, durations):
        segments.append({"start": start, "end": end, "duration": duration})
    return segments, ""


def _volume_stats(final: Path) -> dict[str, float]:
    _, _, stderr = _run_capture(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(final),
            "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-",
        ],
        timeout=180,
    )
    stats: dict[str, float] = {}
    for key, field in (("mean", "mean_volume"), ("max", "max_volume")):
        match = re.search(rf"{field}:\s*(-?[0-9.]+)\s*dB", stderr)
        if match:
            stats[key] = float(match.group(1))
    return stats


def _caption_region_stats(frame: Image.Image, caption_y_fraction: float) -> dict[str, float]:
    gray = frame.convert("L")
    width, height = gray.size
    left, right = int(width * 0.12), int(width * 0.88)
    top = max(0, int(height * caption_y_fraction) - int(height * 0.045))
    bottom = min(height, int(height * caption_y_fraction) + int(height * 0.035))
    histogram = gray.crop((left, top, right, bottom)).histogram()
    total = sum(histogram)
    if not total:
        return {}
    target = int(total * 0.90)
    cumulative = 0
    percentile_90 = 0
    for level, count in enumerate(histogram):
        cumulative += count
        if cumulative >= target:
            percentile_90 = level
            break
    bright_ratio = sum(histogram[185:]) / total
    return {
        "p90_luma": float(percentile_90),
        "bright_ratio": bright_ratio,
    }


def _color_region_stats(frame: Image.Image) -> dict[str, float]:
    rgb = frame.convert("RGB")
    width, height = rgb.size
    region = rgb.crop(
        (int(width * 0.25), int(height * 0.25), int(width * 0.75), int(height * 0.68))
    ).resize((64, 64))
    red, green, blue = ImageStat.Stat(region).mean
    luma = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    return {"luma": luma, "red_blue_bias": red - blue}


def _sample_caption_region(
    video: Path,
    moment: float,
    caption_y_fraction: float,
) -> tuple[dict[str, float], str]:
    try:
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, moment):.3f}",
                "-i", str(video), "-frames:v", "1", "-vf", "scale=320:-1",
                "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, str(exc)
    if result.returncode != 0:
        return {}, result.stderr.decode("utf-8", errors="replace")[-200:]
    try:
        with Image.open(BytesIO(result.stdout)) as frame:
            return _caption_region_stats(frame, caption_y_fraction), ""
    except (OSError, ValueError) as exc:
        return {}, f"Could not decode sampled frame: {exc}"


def _sample_color_region(video: Path, moment: float) -> tuple[dict[str, float], str]:
    try:
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, moment):.3f}",
                "-i", str(video), "-frames:v", "1", "-vf", "scale=320:-1",
                "-f", "image2pipe", "-vcodec", "png", "pipe:1",
            ],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {}, str(exc)
    if result.returncode != 0:
        return {}, result.stderr.decode("utf-8", errors="replace")[-200:]
    try:
        with Image.open(BytesIO(result.stdout)) as frame:
            return _color_region_stats(frame), ""
    except (OSError, ValueError) as exc:
        return {}, f"Could not decode sampled frame: {exc}"


def _loudness(final: Path) -> dict[str, float]:
    code, _, stderr = _run_capture(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(final),
            "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-",
        ],
        timeout=300,
    )
    result: dict[str, float] = {}
    if code != 0:
        return result
    integrated = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", stderr)
    if integrated:
        result["integrated"] = float(integrated[-1])
    peaks = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", stderr)
    if peaks:
        # The last peak block is the true-peak summary.
        result["true_peak"] = float(peaks[-1])
    lra = re.findall(r"LRA:\s*([0-9.]+)\s*LU", stderr)
    if lra:
        result["lra"] = float(lra[-1])
    return result


def _stream_duration(stream: dict[str, Any] | None, fallback: float) -> float:
    if not isinstance(stream, dict):
        return 0.0
    try:
        value = float(stream.get("duration") or 0.0)
    except (TypeError, ValueError):
        value = 0.0
    return value or fallback


def _scene_at(timeline_scenes: list[dict[str, Any]], moment: float) -> str | None:
    for item in timeline_scenes:
        if float(item.get("start", 0.0)) <= moment < float(item.get("end", 0.0)):
            return item.get("scene_id")
    return None


def _visual_tokens(asset: dict[str, Any]) -> set[str]:
    text = " ".join(
        [
            str(asset.get("title") or ""),
            str(asset.get("description") or ""),
            " ".join(str(tag) for tag in asset.get("tags") or []),
        ]
    ).lower()
    ignored = {
        "video", "footage", "stock", "technology", "tech", "business",
        "modern", "people", "person", "background", "close", "shot",
    }
    return {
        token for token in re.findall(r"[a-z0-9]{3,}", text)
        if token not in ignored
    }


def _sample_sticker_region(
    video: Path,
    moment: float,
    bounds: tuple[int, int, int],
) -> tuple[dict[str, float] | None, str]:
    x, y, size = bounds
    code, stdout, stderr = _run_capture(
        [
            "ffmpeg", "-v", "error", "-ss", f"{max(0.0, moment):.3f}",
            "-i", str(video), "-frames:v", "1",
            "-vf", f"crop={size}:{size}:{x}:{y}",
            "-f", "image2pipe", "-vcodec", "png", "pipe:1",
        ],
        timeout=60,
    )
    if code != 0 or not stdout:
        return None, f"frame sample failed: {stderr[-200:]}"
    try:
        with Image.open(BytesIO(stdout)) as frame:
            sample = frame.convert("RGB").resize((64, 64), Image.Resampling.BILINEAR)
            pixels = list(sample.getdata())
        bright = sum(1 for red, green, blue in pixels if min(red, green, blue) >= 180)
        return {"bright_ratio": bright / max(1, len(pixels))}, ""
    except OSError as exc:
        return None, f"frame sample could not be decoded: {exc}"


def _creative_report(project: dict[str, Any], final_path: Path) -> dict[str, Any]:
    scenes = project.get("scenes") or []
    timeline_scenes = (project.get("timeline") or {}).get("scenes") or []
    project_dir = store.project_dir(project["id"])
    render = project.get("render") or {}
    portrait = project.get("format") != "long"
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    def add(
        check_id: str,
        label: str,
        status: str,
        detail: str,
        check_issues: list[dict[str, Any]] | None = None,
    ) -> None:
        found = check_issues or []
        checks.append(
            {
                "id": check_id,
                "label": label,
                "status": status,
                "detail": detail,
                "issues": found,
            }
        )
        issues.extend(found)

    # Relevance uses the already-computed visual ranking and never invents a new
    # score when provider metadata is absent.
    weak_visuals: list[dict[str, Any]] = []
    for scene in scenes:
        selected = ((scene.get("visual") or {}).get("selected") or {})
        score_data = selected.get("score") or {}
        subject_mismatch = (
            score_data.get("subject_match") is False
            and selected.get("kind") != "graphic"
            and str(scene.get("visual_type") or "stock_video") not in {"chart", "map", "motion_graphic", "illustration"}
        )
        if subject_mismatch:
            sid = str(scene.get("scene_id") or "?")
            weak_visuals.append(
                _issue(
                    "creative_visuals",
                    "creative_subject_mismatch",
                    WARN,
                    f"{sid}: selected visual has no matching core subject terms; review or replace it.",
                    sid,
                )
            )
        score = score_data.get("total")
        if score is not None:
            try:
                value = float(score)
            except (TypeError, ValueError):
                continue
            if value < 60 and not subject_mismatch:
                sid = str(scene.get("scene_id") or "?")
                weak_visuals.append(
                    _issue("creative_visuals", "creative_low_relevance", WARN, f"{sid}: visual relevance score is {value:.0f}/100.", sid)
                )
    add(
        "visual_relevance",
        "Visual relevance",
        _status(weak_visuals),
        f"{len(weak_visuals)} scene(s) have a visual score below 60/100" if weak_visuals else "Selected visual scores are on target",
        weak_visuals,
    )

    repeated_visuals: list[dict[str, Any]] = []
    visual_history: list[tuple[str, str, set[str]]] = []
    for scene in scenes:
        selected = ((scene.get("visual") or {}).get("selected") or {})
        asset_id = str(selected.get("asset_id") or "")
        visual_type = str(scene.get("visual_type") or "stock_video")
        if visual_type in {"chart", "map", "motion_graphic"} or selected.get("kind") == "graphic":
            continue
        tokens = _visual_tokens(selected)
        sid = str(scene.get("scene_id") or "?")
        closest: tuple[str, float] | None = None
        for prior_id, prior_asset_id, prior_tokens in visual_history:
            similarity = 1.0 if asset_id and asset_id == prior_asset_id else 0.0
            if tokens and prior_tokens:
                union = len(tokens | prior_tokens)
                similarity = max(similarity, len(tokens & prior_tokens) / union if union else 0.0)
            if similarity >= 0.7 and (closest is None or similarity > closest[1]):
                closest = (prior_id, similarity)
        if closest:
            repeated_visuals.append(
                _issue(
                    "creative_diversity",
                    "creative_repetitive_visual",
                    WARN,
                    f"{sid}: visual is very similar to earlier scene {closest[0]} (similarity {closest[1]:.0%}).",
                    sid,
                )
            )
        visual_history.append((sid, asset_id, tokens))
    add(
        "visual_diversity",
        "Visual diversity",
        _status(repeated_visuals),
        f"{len(repeated_visuals)} scene(s) reuse or closely resemble an earlier visual" if repeated_visuals else "No repeated or closely related stock visuals detected",
        repeated_visuals,
    )

    pacing_issues: list[dict[str, Any]] = []
    durations: list[float] = []
    for scene in scenes:
        try:
            duration = float((scene.get("render") or {}).get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration:
            durations.append(duration)
            if duration > MAX_CREATIVE_SCENE_SECONDS:
                sid = str(scene.get("scene_id") or "?")
                pacing_issues.append(
                    _issue(
                        "creative_pacing",
                        "creative_long_scene",
                        WARN,
                        f"{sid}: scene runs {duration:.1f}s; consider a visual change before the narration ends (target ≤{MAX_CREATIVE_SCENE_SECONDS:g}s).",
                        sid,
                    )
                )
    avg_duration = sum(durations) / len(durations) if durations else 0.0
    add(
        "pacing",
        "Scene pacing",
        _status(pacing_issues) if durations else "skip",
        f"Average scene duration {avg_duration:.1f}s" if durations else "No rendered scene durations available",
        pacing_issues,
    )

    pause_issues: list[dict[str, Any]] = []
    measured_pause_scenes = 0
    for scene in scenes:
        words = (scene.get("voice") or {}).get("words") or []
        timed_words: list[tuple[float, float, str]] = []
        for word in words:
            if not isinstance(word, dict):
                continue
            try:
                start = float(word.get("start"))
                end = float(word.get("end"))
            except (TypeError, ValueError):
                continue
            if start < 0 or end <= start:
                continue
            timed_words.append((start, end, str(word.get("word") or "")))
        timed_words.sort(key=lambda word: word[0])
        if len(timed_words) < 2:
            continue
        measured_pause_scenes += 1
        sid = str(scene.get("scene_id") or "?")
        for prior, current in zip(timed_words, timed_words[1:]):
            gap = current[0] - prior[1]
            sentence_end = prior[2].rstrip(" \t\r\n\"')]}").endswith((".", "!", "?"))
            threshold = 2.6 if sentence_end else 1.8
            if gap > threshold:
                pause_issues.append(
                    _issue(
                        "creative_audio",
                        "creative_long_narration_pause",
                        WARN,
                        f"{sid}: {gap:.1f}s pause between '{prior[2]}' and '{current[2]}'; check narration rhythm.",
                        sid,
                    )
                )
    add(
        "narration_rhythm",
        "Narration pause rhythm",
        _status(pause_issues) if measured_pause_scenes else "skip",
        f"{len(pause_issues)} long narration pause(s) detected" if pause_issues else (
            f"Checked word timing in {measured_pause_scenes} scene(s); no unusually long pauses detected"
            if measured_pause_scenes else "No word timing data available to analyse"
        ),
        pause_issues,
    )

    static_issues: list[dict[str, Any]] = []
    if final_path.exists():
        frozen, error = _freeze_segments(final_path)
        if error:
            add("static_scenes", "Long static scenes", "skip", error)
        else:
            for segment in frozen:
                if segment["duration"] < 3.5:
                    continue
                sid = _scene_at(timeline_scenes, segment["start"])
                static_issues.append(
                    _issue(
                        "creative_motion",
                        "creative_static_scene",
                        WARN,
                        f"{segment['start']:.1f}s–{segment['end']:.1f}s is visually static for {segment['duration']:.1f}s.",
                        sid,
                    )
                )
            add(
                "static_scenes",
                "Long static scenes",
                _status(static_issues),
                f"{len(static_issues)} long static interval(s) detected" if static_issues else "No long static intervals detected",
                static_issues,
            )
    else:
        add("static_scenes", "Long static scenes", "skip", "No final video to analyse")

    color_samples: list[tuple[str, dict[str, float] | None]] = []
    color_errors: list[str] = []
    for scene in scenes:
        part = scene.get("render") or {}
        part_path = store.project_file(project["id"], part.get("part")) if part.get("part") else None
        if part_path is None or not part_path.is_file():
            continue
        try:
            duration = float(part.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        metrics, error = _sample_color_region(part_path, min(max(0.0, duration * 0.55), max(0.0, duration - 0.1)))
        scene_id = str(scene.get("scene_id") or "?")
        if error:
            color_errors.append(f"{scene_id}: {error}")
            color_samples.append((scene_id, None))
        elif metrics:
            color_samples.append((scene_id, metrics))

    color_issues: list[dict[str, Any]] = []
    for (prior_id, prior), (scene_id, current) in zip(color_samples, color_samples[1:]):
        if prior is None or current is None:
            continue
        luma_delta = abs(current["luma"] - prior["luma"])
        cast_delta = abs(current["red_blue_bias"] - prior["red_blue_bias"])
        if luma_delta >= 38 or cast_delta >= 25:
            color_issues.append(
                _issue(
                    "creative_color",
                    "creative_color_jump",
                    WARN,
                    f"{prior_id} → {scene_id}: sampled exposure or colour cast changes sharply; review continuity across the cut.",
                    scene_id,
                )
            )
    color_issues.extend(
        _issue(
            "creative_color",
            "creative_color_sample_failed",
            WARN,
            f"Color continuity could not be sampled: {detail}",
        )
        for detail in color_errors
    )
    add(
        "color_continuity",
        "Color continuity",
        _status(color_issues) if any(metrics for _, metrics in color_samples) or color_errors else "skip",
        f"{len(color_issues)} possible color discontinuity(ies) across {sum(metrics is not None for _, metrics in color_samples)} sampled scene(s)"
        if color_issues
        else (f"Sampled {sum(metrics is not None for _, metrics in color_samples)} scene(s); no large exposure or cast jumps detected" if color_samples else "No rendered scene frames available to sample"),
        color_issues,
    )

    width = 1080 if portrait else 1920
    min_caption_size = 44 if portrait else 32
    caption_issues: list[dict[str, Any]] = []
    measured_captions = 0
    for scene in scenes:
        part = scene.get("render") or {}
        sizes = []
        for value in part.get("caption_font_sizes") or []:
            try:
                sizes.append(int(value))
            except (TypeError, ValueError):
                continue
        if not sizes:
            continue
        measured_captions += 1
        if min(sizes) < min_caption_size:
            sid = str(scene.get("scene_id") or "?")
            caption_issues.append(
                _issue(
                    "creative_captions",
                    "creative_small_caption",
                    WARN,
                    f"{sid}: smallest caption is {min(sizes)}px on a {width}px canvas; target at least {min_caption_size}px.",
                    sid,
                )
            )
    add(
        "caption_readability",
        "Subtitle readability",
        _status(caption_issues) if measured_captions else "skip",
        f"{len(caption_issues)} scene(s) use captions below the readability target" if measured_captions else "No rendered caption measurements available",
        caption_issues,
    )

    contrast_issues: list[dict[str, Any]] = []
    contrast_errors: list[str] = []
    contrast_samples = 0
    canvas_height = 1920 if portrait else 1080
    default_caption_y = 0.80 if portrait else 0.92
    for scene in scenes:
        part = scene.get("render") or {}
        part_path = store.project_file(project["id"], part.get("part")) if part.get("part") else None
        if part_path is None or not part_path.is_file():
            continue
        try:
            caption_y_fraction = float(part.get("caption_y") or canvas_height * default_caption_y) / canvas_height
            duration = float(part.get("duration") or 0.0)
        except (TypeError, ValueError):
            caption_y_fraction = default_caption_y
            duration = 0.0
        if not 0.0 < caption_y_fraction < 1.0:
            caption_y_fraction = default_caption_y
        moment = max(0.0, min(duration * 0.55, max(0.0, duration - 0.15)))
        metrics, error = _sample_caption_region(part_path, moment, caption_y_fraction)
        if error:
            contrast_errors.append(f"{scene.get('scene_id') or '?'}: {error}")
            continue
        if not metrics:
            continue
        contrast_samples += 1
        if metrics["p90_luma"] >= 190 and metrics["bright_ratio"] >= 0.18:
            sid = str(scene.get("scene_id") or "?")
            contrast_issues.append(
                _issue(
                    "creative_captions",
                    "creative_caption_background",
                    WARN,
                    f"{sid}: sampled subtitle background is bright (90th-percentile luma {metrics['p90_luma']:.0f}); review text contrast.",
                    sid,
                )
            )
    contrast_issues.extend(
        _issue(
            "creative_captions",
            "creative_caption_sample_failed",
            WARN,
            f"Subtitle contrast could not be sampled: {detail}",
        )
        for detail in contrast_errors
    )
    add(
        "caption_contrast",
        "Rendered subtitle contrast",
        _status(contrast_issues) if contrast_samples or contrast_errors else "skip",
        f"{len(contrast_issues)} subtitle contrast issue(s) across {contrast_samples} sampled scene(s)"
        if contrast_issues
        else (f"Sampled {contrast_samples} subtitle region(s); no bright-background risk detected" if contrast_samples else "No rendered scene frames available to sample"),
        contrast_issues,
    )

    audio_mix = render.get("audio_mix") or {}
    music_path = project_dir / "render" / "work" / "music.wav"
    if audio_mix.get("music_enabled") is False or not music_path.exists():
        add("narration_music_balance", "Narration / music balance", "skip", "No generated music bed is present")
    else:
        gain = audio_mix.get("music_gain", 0.11)
        try:
            gain = float(gain)
        except (TypeError, ValueError):
            gain = 0.11
        voice_means: list[float] = []
        for scene in scenes:
            voice = scene.get("voice") or {}
            voice_path = store.project_file(project["id"], voice.get("path")) if voice.get("path") else None
            if voice_path is None or not voice_path.exists():
                continue
            value = _volume_stats(voice_path).get("mean")
            if value is not None:
                voice_means.append(value)
        music_mean = _volume_stats(music_path).get("mean")
        if not voice_means or music_mean is None or gain <= 0:
            add("narration_music_balance", "Narration / music balance", "skip", "Could not measure narration and music stems")
        else:
            margin = sum(voice_means) / len(voice_means) - (music_mean + 20 * math.log10(gain))
            balance_issues = []
            if margin < 8:
                balance_issues.append(
                    _issue(
                        "creative_audio",
                        "creative_music_competition",
                        WARN,
                        f"Estimated narration-to-music margin is {margin:.1f} dB before sidechain ducking; target at least 8 dB.",
                    )
                )
            add(
                "narration_music_balance",
                "Narration / music balance",
                _status(balance_issues),
                f"Estimated narration-to-bed margin {margin:.1f} dB before sidechain ducking",
                balance_issues,
            )

    # Transition variety across the rendered timeline.
    timeline_transitions = (project.get("timeline") or {}).get("transitions") or []
    transition_issues: list[dict[str, Any]] = []
    if len(timeline_transitions) >= 2:
        prev_type: str | None = None
        for idx, item in enumerate(timeline_transitions, start=1):
            cur_type = str((item or {}).get("type") or "")
            if cur_type and cur_type != "none" and cur_type == prev_type:
                transition_issues.append(
                    _issue(
                        "creative_editing",
                        "creative_repeated_transition",
                        WARN,
                        f"Transition #{idx} repeats '{cur_type}' back-to-back; vary transitions for smoother pacing.",
                    )
                )
            prev_type = cur_type
        add(
            "transition_variety",
            "Transition variety",
            _status(transition_issues),
            f"{len(transition_issues)} repeated transition(s) detected"
            if transition_issues
            else f"All {len(timeline_transitions)} transition(s) vary across adjacent cuts",
            transition_issues,
        )
    else:
        add("transition_variety", "Transition variety", "skip", "Not enough timeline transitions to evaluate")

    # Source attribution and licensing completeness for editorial output.
    attr_issues: list[dict[str, Any]] = []
    checked_assets = 0
    for scene in scenes:
        selected = (scene.get("visual") or {}).get("selected") or {}
        if not selected:
            continue
        checked_assets += 1
        attribution = selected.get("attribution") or {}
        if not attribution.get("license") or not attribution.get("author"):
            sid = str(scene.get("scene_id") or "?")
            attr_issues.append(
                _issue(
                    "creative_attribution",
                    "creative_missing_license_metadata",
                    WARN,
                    f"{sid}: selected visual is missing author or license attribution metadata.",
                    sid,
                )
            )
    add(
        "media_attribution",
        "Media licensing & attribution",
        _status(attr_issues) if checked_assets else "skip",
        f"{len(attr_issues)} scene(s) missing complete license/attribution metadata"
        if attr_issues
        else (f"All {checked_assets} selected visual(s) carry author and license metadata" if checked_assets else "No visuals to verify"),
        attr_issues,
    )

    recommendations = []
    seen_codes: set[str] = set()
    for item in issues:
        code = str(item.get("code") or "")
        if code in seen_codes:
            continue
        seen_codes.add(code)
        recommendations.append(str(item.get("message") or ""))
        if len(recommendations) >= 6:
            break

    warning_count = sum(issue["severity"] == WARN for issue in issues)
    fail_count = sum(issue["severity"] == FAIL for issue in issues)
    score = max(0, min(100, 100 - fail_count * 12 - warning_count * 3))
    return {
        "status": "fail" if fail_count else ("warn" if warning_count else "pass"),
        "score": score,
        "fail_count": fail_count,
        "warn_count": warning_count,
        "checks": checks,
        "issues": issues,
        "recommendations": recommendations,
        "generated_at": now_iso(),
    }


def evaluate(project: dict[str, Any]) -> dict[str, Any]:
    """Run the full quality gate against a rendered project (pure inspection)."""
    project_id = project["id"]
    project_dir = store.project_dir(project_id)
    scenes = project.get("scenes") or []
    settings = store.load_settings()
    min_score = float(settings.get("visual_min_score", 45))
    render = project.get("render") or {}
    timeline = project.get("timeline") or {}
    timeline_scenes = timeline.get("scenes") or []
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    def add(check_id: str, label: str, check_issues: list[dict[str, Any]], ok_detail: str, *, skipped: str | None = None) -> None:
        status = "skip" if skipped else _status(check_issues)
        detail = skipped or (check_issues[0]["message"] if check_issues else ok_detail)
        checks.append(
            {
                "id": check_id,
                "label": label,
                "status": status,
                "detail": detail,
                "issues": check_issues,
            }
        )
        issues.extend(check_issues)

    # --- Script / scenes --------------------------------------------------
    script_issues: list[dict[str, Any]] = []
    if not scenes:
        script_issues.append(_issue("script", "no_scenes", FAIL, "No scenes exist; generate a script first."))
    for scene in scenes:
        sid = scene.get("scene_id")
        if not str(scene.get("narration") or "").strip():
            script_issues.append(_issue("script", "empty_narration", FAIL, f"{sid}: narration is empty.", sid))
    add("script", "Script & scene breakdown", script_issues, f"{len(scenes)} scenes with narration")

    # --- Visual selection -------------------------------------------------
    missing_issues: list[dict[str, Any]] = []
    relevance_issues: list[dict[str, Any]] = []
    resolution_issues: list[dict[str, Any]] = []
    attribution_issues: list[dict[str, Any]] = []
    safety_issues: list[dict[str, Any]] = []
    license_issue_for: dict[str, str] = {}
    selected_ids: dict[str, list[str]] = {}

    for scene in scenes:
        sid = scene.get("scene_id") or "?"
        visual_type = str(scene.get("visual_type") or "stock_video")
        selected = (scene.get("visual") or {}).get("selected")
        if not isinstance(selected, dict) or not selected.get("asset_id"):
            missing_issues.append(
                _issue("visuals_selected", "visual_missing", FAIL, f"{sid}: no visual asset selected.", sid)
            )
            continue
        asset_id = str(selected.get("asset_id"))
        selected_ids.setdefault(asset_id, []).append(sid)
        provider = str(selected.get("provider") or "")
        kind = str(selected.get("kind") or "")
        local = store.resolve_asset_path(selected)
        if local is None:
            missing_issues.append(
                _issue(
                    "visuals_selected",
                    "visual_not_downloaded",
                    FAIL,
                    f"{sid}: selected visual {asset_id} is not available on disk.",
                    sid,
                )
            )
        width = int(selected.get("width") or 0)
        height = int(selected.get("height") or 0)
        long_edge = max(width, height)
        score = selected.get("score") or {}
        total = score.get("total")
        planned_generated = visual_type in {"chart", "map", "illustration", "motion_graphic"} or (
            provider == "silicon_sutra"
        )
        if kind == "graphic" and not planned_generated and provider == "silicon_sutra":
            # Fallback graphic for a scene that planned stock/photography.
            relevance_issues.append(
                _issue(
                    "visual_relevance",
                    "visual_fallback_graphic",
                    WARN,
                    f"{sid}: no stock asset cleared the bar; an original graphic was used.",
                    sid,
                )
            )
        elif total is not None and not planned_generated:
            try:
                value = float(total)
            except (TypeError, ValueError):
                value = 100.0
            if value < min(25.0, min_score * 0.6):
                relevance_issues.append(
                    _issue(
                        "visual_relevance",
                        "visual_irrelevant",
                        FAIL,
                        f"{sid}: visual relevance {value:.0f} is below the acceptance floor ({min_score:.0f}).",
                        sid,
                    )
                )
            elif value < min_score:
                relevance_issues.append(
                    _issue(
                        "visual_relevance",
                        "visual_low_relevance",
                        WARN,
                        f"{sid}: visual relevance {value:.0f} is below the target threshold ({min_score:.0f}).",
                        sid,
                    )
                )
        if local is not None and kind in {"video", "image"}:
            if not width or not height:
                try:
                    info = probe(local)
                    width, height = info["width"], info["height"]
                except Exception:
                    width = height = 0
            long_edge = max(width, height)
            if 0 < long_edge < 720:
                resolution_issues.append(
                    _issue(
                        "visual_resolution",
                        "visual_low_resolution",
                        FAIL,
                        f"{sid}: {kind} source is only {width}x{height}.",
                        sid,
                    )
                )
            elif 0 < long_edge < 1080:
                resolution_issues.append(
                    _issue(
                        "visual_resolution",
                        "visual_soft_resolution",
                        WARN,
                        f"{sid}: {kind} source is {width}x{height}; a softer crop/upscale may show.",
                        sid,
                    )
                )
        if provider in {"pixabay", "pexels"}:
            attribution = selected.get("attribution") or {}
            if not attribution.get("author") or not attribution.get("license"):
                attribution_issues.append(
                    _issue(
                        "visual_attribution",
                        "missing_attribution",
                        WARN,
                        f"{sid}: stock asset is missing author or license attribution.",
                        sid,
                    )
                )
            license_issue_for[asset_id] = sid
        if provider == "gemini" and visual_type in {"stock_video", "photograph", "split_screen"}:
            safety_issues.append(
                _issue(
                    "visual_safety",
                    "ai_visual_as_real",
                    FAIL,
                    f"{sid}: an AI-generated image is being used as real footage/photography.",
                    sid,
                )
            )
        if (
            selected.get("is_ai_generated")
            and provider in {"pixabay", "pexels"}
            and visual_type in {"stock_video", "photograph", "split_screen"}
        ):
            safety_issues.append(
                _issue(
                    "visual_safety",
                    "ai_generated_stock",
                    WARN,
                    f"{sid}: provider flagged this asset as AI-generated; verify it does not imply a real event.",
                    sid,
                )
            )

    add(
        "visuals_selected",
        "Every scene has a usable visual",
        missing_issues,
        f"{len(scenes)} selected visuals available on disk",
    )
    add("visual_relevance", "Visual relevance to script", relevance_issues, "All selected visuals meet the relevance bar")
    add("visual_resolution", "Source resolution", resolution_issues, "All footage and photos are HD or better")
    add("visual_attribution", "Stock attribution", attribution_issues, "Every stock asset carries author and license")
    add("visual_safety", "No fabricated news imagery", safety_issues, "No AI imagery presented as real footage")

    # --- Duplicate visuals ------------------------------------------------
    dup_issues: list[dict[str, Any]] = []
    for asset_id, owners in selected_ids.items():
        if len(owners) > 1:
            for owner in owners[1:]:
                dup_issues.append(
                    _issue(
                        "visual_dedupe",
                        "visual_duplicate",
                        FAIL,
                        f"{owner}: the same asset ({asset_id}) is already used in {owners[0]}.",
                        owner,
                    )
                )
    add("visual_dedupe", "No duplicate visuals", dup_issues, "Every scene uses a distinct visual")

    # --- Topic-aware sticker artwork ------------------------------------
    sticker_scene_count = 0
    sticker_relevance_issues: list[dict[str, Any]] = []
    sticker_asset_issues: list[dict[str, Any]] = []
    sticker_visibility_issues: list[dict[str, Any]] = []
    sticker_position_issues: list[dict[str, Any]] = []
    sticker_overlap_issues: list[dict[str, Any]] = []
    sticker_timing_issues: list[dict[str, Any]] = []

    for scene in scenes:
        metadata = scene.get("visual_metadata")
        if not isinstance(metadata, dict):
            continue
        sticker_id = str(metadata.get("sticker_id") or "none")
        if sticker_id == "none" or not metadata.get("enabled", True):
            continue
        sticker_scene_count += 1
        sid = str(scene.get("scene_id") or "?")
        asset = stickers.STICKERS.get(sticker_id)
        if asset is None:
            sticker_asset_issues.append(
                _issue("sticker_assets", "sticker_asset_missing", FAIL, f"{sid}: sticker '{sticker_id}' is not in the controlled catalogue.", sid)
            )
            continue
        if metadata.get("sticker_category") != asset.category:
            sticker_asset_issues.append(
                _issue("sticker_assets", "sticker_category_mismatch", FAIL, f"{sid}: sticker category does not match the catalogue asset.", sid)
            )
        if stickers.relevance_score(sticker_id, scene) == 0:
            sticker_relevance_issues.append(
                _issue("sticker_relevance", "sticker_subject_mismatch", WARN, f"{sid}: selected illustration has no clear keyword match to the narration or visual plan.", sid)
            )

        part = scene.get("render") or {}
        part_path = store.project_file(project_id, part.get("part")) if part.get("part") else None
        if part_path is None or not part_path.is_file():
            continue
        if (
            part.get("sticker_id") != sticker_id
            or not part.get("sticker_visible")
        ):
            sticker_visibility_issues.append(
                _issue("sticker_visibility", "sticker_not_rendered", FAIL, f"{sid}: the enabled sticker is missing from the rendered scene.", sid)
            )
            continue

        position = str(metadata.get("screen_position") or "")
        if position not in stickers.SCREEN_POSITIONS:
            sticker_position_issues.append(
                _issue("sticker_position", "sticker_position_invalid", FAIL, f"{sid}: sticker position is not a supported safe-area location.", sid)
            )
            continue
        try:
            entrance = float(metadata.get("entrance_time") or 0.0)
            exit_time = float(metadata.get("exit_time") or 0.0)
            animation_duration = float(metadata.get("animation_duration") or 0.0)
            narration_start = float(metadata.get("narration_start") or 0.0)
            narration_end = float(metadata.get("narration_end") or 0.0)
            scale = float(metadata.get("scale") or 1.0)
            scene_duration = float(part.get("duration") or 0.0)
        except (TypeError, ValueError):
            entrance = exit_time = animation_duration = narration_start = narration_end = scale = scene_duration = 0.0
        if (
            animation_duration <= 0
            or entrance < 0
            or exit_time <= entrance
            or scene_duration <= 0
            or exit_time > scene_duration + 0.1
            or narration_end <= narration_start
            or str(metadata.get("animation_type") or "") not in stickers.ANIMATION_TYPES
        ):
            sticker_timing_issues.append(
                _issue("sticker_timing", "sticker_timing_invalid", FAIL, f"{sid}: sticker animation or narration timing is invalid.", sid)
            )
        expected_start = float(scene.get("start_time") or 0.0)
        expected_end = float(scene.get("end_time") or 0.0)
        if expected_end > expected_start and (
            abs(narration_start - expected_start) > 0.5
            or abs(narration_end - expected_end) > 0.5
        ):
            sticker_timing_issues.append(
                _issue("sticker_timing", "sticker_narration_timing_drift", WARN, f"{sid}: sticker narration timing differs from the planned scene timing.", sid)
            )

        width = int(part.get("width") or timeline.get("width") or (1920 if not portrait else 1080))
        height = int(part.get("height") or timeline.get("height") or (1080 if not portrait else 1920))
        x, y, sticker_size = stickers.sticker_bounds(
            position,
            width=width,
            height=height,
            scale=max(0.55, min(1.25, scale or 1.0)),
        )
        if x < 0 or y < 0 or x + sticker_size > width or y + sticker_size > height:
            sticker_position_issues.append(
                _issue("sticker_position", "sticker_out_of_frame", FAIL, f"{sid}: sticker extends beyond the rendered frame.", sid)
            )

        caption_y = int(part.get("caption_y") or height * (0.80 if portrait else 0.92))
        font_sizes = [
            int(value)
            for value in (part.get("caption_font_sizes") or [])
            if str(value).isdigit()
        ]
        caption_size = max(font_sizes or [64 if portrait else 48])
        caption_top = max(0, caption_y - int(caption_size * 2.15))
        caption_bottom = min(height, caption_y + int(caption_size * 0.25))
        if y < caption_bottom and y + sticker_size > caption_top:
            sticker_overlap_issues.append(
                _issue("sticker_caption_overlap", "sticker_caption_overlap", FAIL, f"{sid}: sticker placement overlaps the narration-caption safe area.", sid)
            )
        sample_moment = min(
            max(0.0, entrance + min(0.8, animation_duration)),
            max(0.0, exit_time - 0.1),
        )
        sample, sample_error = _sample_sticker_region(
            part_path,
            sample_moment,
            (x, y, sticker_size),
        )
        if sample and sample["bright_ratio"] < 0.08:
            sticker_visibility_issues.append(
                _issue("sticker_visibility", "sticker_low_contrast", WARN, f"{sid}: the sticker region is unusually dark; check contrast against the selected visual.", sid)
            )
        elif sample_error:
            store.log(project_id, "qa", f"{sid}: sticker visibility sample skipped: {sample_error}", "warn")

    no_active_stickers = sticker_scene_count == 0
    add(
        "sticker_relevance",
        "Sticker and narration relevance",
        sticker_relevance_issues,
        "Enabled stickers match their scene concepts",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    add(
        "sticker_assets",
        "Sticker catalogue assets",
        sticker_asset_issues,
        "Every enabled sticker exists in the local catalogue",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    add(
        "sticker_visibility",
        "Sticker visibility",
        sticker_visibility_issues,
        "Enabled stickers appear in rendered scenes",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    add(
        "sticker_position",
        "Sticker safe-area positioning",
        sticker_position_issues,
        "Sticker bounds fit the rendered frame",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    add(
        "sticker_caption_overlap",
        "Sticker and caption overlap",
        sticker_overlap_issues,
        "Sticker placements avoid the caption safe area",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    add(
        "sticker_timing",
        "Sticker animation timing",
        sticker_timing_issues,
        "Sticker entrances and exits fit narration timing",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )
    density_issues: list[dict[str, Any]] = []
    if scenes and sticker_scene_count / len(scenes) > 0.8 and len(scenes) >= 5:
        density_issues.append(
            _issue("sticker_density", "sticker_density_high", WARN, f"{sticker_scene_count}/{len(scenes)} scenes use stickers; leave visual breathing room.")
        )
    add(
        "sticker_density",
        "Sticker animation density",
        density_issues,
        f"{sticker_scene_count}/{len(scenes)} scenes use sticker illustrations",
        skipped="No scenes intentionally use stickers" if no_active_stickers else None,
    )

    # --- Rendered scene parts, subtitles, per-scene A/V -------------------
    part_issues: list[dict[str, Any]] = []
    subtitle_issues: list[dict[str, Any]] = []
    scene_sync_issues: list[dict[str, Any]] = []
    for scene in scenes:
        sid = scene.get("scene_id") or "?"
        part_meta = scene.get("render") or {}
        part_rel = part_meta.get("part")
        part_path = store.project_file(project_id, part_rel)
        if not part_path or not part_path.exists():
            part_issues.append(
                _issue("render_parts", "scene_not_rendered", FAIL, f"{sid}: rendered scene part is missing.", sid)
            )
            continue
        if part_path.stat().st_size < 10_000:
            part_issues.append(
                _issue("render_parts", "scene_part_corrupt", FAIL, f"{sid}: rendered scene part is suspiciously small.", sid)
            )
        if part_meta.get("caption_overflow"):
            subtitle_issues.append(
                _issue(
                    "subtitles",
                    "subtitle_overflow",
                    FAIL,
                    f"{sid}: a caption exceeds the mobile-safe text width.",
                    sid,
                )
            )
        if part_meta.get("subtitle_fallback"):
            subtitle_issues.append(
                _issue(
                    "subtitles",
                    "subtitle_missing",
                    FAIL,
                    f"{sid}: subtitle burn-in failed; captions are missing from this scene.",
                    sid,
                )
            )
        if int(part_meta.get("caption_lines") or 0) > 2:
            subtitle_issues.append(
                _issue(
                    "subtitles",
                    "subtitle_too_many_lines",
                    FAIL,
                    f"{sid}: captions wrap onto more than two lines.",
                    sid,
                )
            )
        if int(part_meta.get("caption_events") or 0) == 0 and str(scene.get("narration") or "").strip():
            subtitle_issues.append(
                _issue("subtitles", "subtitle_events_missing", FAIL, f"{sid}: no word-synced caption events were produced.", sid)
            )
        voice = scene.get("voice") or {}
        voice_duration = 0.0
        try:
            voice_duration = float(voice.get("duration") or 0.0)
        except (TypeError, ValueError):
            voice_duration = 0.0
        voice_path = store.project_file(project_id, voice.get("path"))
        if not voice_duration or voice_path is None or not voice_path.exists():
            scene_sync_issues.append(
                _issue("scene_sync", "voice_missing", FAIL, f"{sid}: narration audio is missing.", sid)
            )
            continue
        try:
            part_duration = float(part_meta.get("duration") or 0.0)
        except (TypeError, ValueError):
            part_duration = 0.0
        expected = voice_duration + 0.42
        drift = abs(part_duration - expected)
        if drift > 0.4:
            scene_sync_issues.append(
                _issue(
                    "scene_sync",
                    "scene_av_drift",
                    FAIL,
                    f"{sid}: scene duration {part_duration:.2f}s does not match narration {voice_duration:.2f}s "
                    f"(drift {drift:.2f}s).",
                    sid,
                )
            )
    add("render_parts", "Rendered scene parts", part_issues, f"{len(scenes)}/{len(scenes)} scene parts present")
    add("subtitles", "Word-synced captions & overflow", subtitle_issues, "Captions fit the safe area in every scene")
    add("scene_sync", "Per-scene narration sync", scene_sync_issues, "Every scene matches its narration timing")

    # --- Final video ------------------------------------------------------
    final_path = store.project_file(project_id, render.get("path") or "render/final.mp4") or (project_dir / "render" / "final.mp4")
    if not render or not final_path.exists():
        add("video_file", "Final video file", [_issue("video_file", "video_missing", FAIL, "Final rendered video is missing.")], "")
        add("aspect_ratio", "Aspect ratio", [], "", skipped="No final video")
        add("fps", "Frame rate", [], "", skipped="No final video")
        add("final_av_sync", "Final audio/video sync", [], "", skipped="No final video")
        add("duration", "Duration", [], "", skipped="No final video")
        add("black_frames", "Black frames", [], "", skipped="No final video")
        add("audio", "Audio presence", [], "", skipped="No final video")
        add("loudness", "Loudness", [], "", skipped="No final video")
        video_meta: dict[str, Any] = {}
    else:
        add("video_file", "Final video file", [], f"{render.get('path')} ({final_path.stat().st_size / 1e6:.1f} MB)")
        info = probe(final_path)
        final_duration = float(info.get("duration") or 0.0)
        width, height = int(info.get("width") or 0), int(info.get("height") or 0)
        fps = float(info.get("fps") or 0.0)
        portrait = project.get("format") != "long"
        expected_w, expected_h = (1080, 1920) if portrait else (1920, 1080)
        video_meta = {
            "width": width,
            "height": height,
            "fps": fps,
            "duration": round(final_duration, 3),
            "size": info.get("size", 0),
            "has_audio": bool(info.get("audio")),
            "video_duration": round(float((info.get("video") or {}).get("duration") or final_duration), 3),
            "audio_duration": round(float((info.get("audio") or {}).get("duration") or 0.0), 3),
        }

        aspect_issues: list[dict[str, Any]] = []
        if (width, height) != (expected_w, expected_h):
            aspect_issues.append(
                _issue(
                    "aspect_ratio",
                    "wrong_dimensions",
                    FAIL,
                    f"Final video is {width}x{height}; expected {expected_w}x{expected_h} "
                    f"({'9:16' if portrait else '16:9'}).",
                )
            )
        add("aspect_ratio", "Aspect ratio", aspect_issues, f"{width}x{height} ({'9:16' if portrait else '16:9'})")

        expected_fps = float(timeline.get("fps") or render.get("fps") or 30)
        fps_issues: list[dict[str, Any]] = []
        if abs(fps - expected_fps) > 0.2:
            fps_issues.append(
                _issue("fps", "wrong_fps", FAIL, f"Final video is {fps:.2f} fps; expected {expected_fps:.0f} fps.")
            )
        add("fps", "Frame rate", fps_issues, f"{fps:.2f} fps")

        sync_issues: list[dict[str, Any]] = []
        video_dur = float((info.get("video") or {}).get("duration") or final_duration)
        audio_stream = info.get("audio")
        audio_dur = float((audio_stream or {}).get("duration") or final_duration) if audio_stream else 0.0
        if audio_stream:
            drift = abs(video_dur - audio_dur)
            if drift > 0.35:
                sync_issues.append(
                    _issue(
                        "final_av_sync",
                        "final_av_drift",
                        FAIL,
                        f"Final audio ({audio_dur:.2f}s) and video ({video_dur:.2f}s) differ by {drift:.2f}s.",
                    )
                )
        else:
            sync_issues.append(_issue("final_av_sync", "audio_stream_missing", FAIL, "Final video has no audio stream."))
        add("final_av_sync", "Final audio/video sync", sync_issues, f"Audio {audio_dur:.2f}s / video {video_dur:.2f}s")

        duration_issues: list[dict[str, Any]] = []
        expected_total = float(timeline.get("total_duration") or render.get("expected_duration") or 0.0)
        if expected_total > 0 and abs(final_duration - expected_total) > 0.6:
            duration_issues.append(
                _issue(
                    "duration",
                    "duration_mismatch",
                    FAIL,
                    f"Final duration {final_duration:.2f}s differs from the timeline ({expected_total:.2f}s).",
                )
            )
        target = float(project.get("target_duration") or 55)
        tolerance = max(8.0, target * 0.25)
        if final_duration and abs(final_duration - target) > tolerance:
            duration_issues.append(
                _issue(
                    "duration",
                    "duration_off_target",
                    WARN,
                    f"Final duration {final_duration:.1f}s is far from the {target:.0f}s target.",
                )
            )
        add("duration", "Duration", duration_issues, f"{final_duration:.2f}s (timeline {expected_total:.2f}s)")

        # Black frames.
        segments, black_error = _black_segments(final_path)
        if black_error:
            add("black_frames", "Black frames", [], "", skipped=f"Could not analyse video: {black_error}")
        else:
            black_issues: list[dict[str, Any]] = []
            for segment in segments:
                if segment["duration"] < 0.45:
                    continue
                sid = _scene_at(timeline_scenes, segment["start"])
                black_issues.append(
                    _issue(
                        "black_frames",
                        "black_frames",
                        FAIL,
                        f"{segment['start']:.2f}s–{segment['end']:.2f}s is black for {segment['duration']:.2f}s"
                        + (f" ({sid})." if sid else "."),
                        sid,
                    )
                )
            add("black_frames", "Black frames", black_issues, "No black segments detected")

        # Audio presence + silence + loudness.
        audio_issues: list[dict[str, Any]] = []
        loudness_issues: list[dict[str, Any]] = []
        if not audio_stream:
            audio_issues.append(_issue("audio", "audio_missing", FAIL, "Final video has no audio stream."))
            add("audio", "Audio presence", audio_issues, "")
            add("loudness", "Loudness", [], "", skipped="No audio stream")
        else:
            stats = _volume_stats(final_path)
            loud = _loudness(final_path)
            if "mean" in stats and stats["mean"] <= -45.0:
                audio_issues.append(
                    _issue("audio", "audio_silent", FAIL, f"Audio is effectively silent (mean volume {stats['mean']:.1f} dB).")
                )
            elif "max" in stats and stats["max"] <= -30.0:
                audio_issues.append(
                    _issue("audio", "audio_too_quiet", FAIL, f"Audio peaks at only {stats['max']:.1f} dB.")
                )
            if "integrated" not in loud:
                loudness_issues.append(
                    _issue("loudness", "loudness_unmeasured", WARN, "Integrated loudness could not be measured.")
                )
            else:
                target_lufs = -14.0
                try:
                    target_lufs = float(str(settings.get("target_lufs") or -14))
                except (TypeError, ValueError):
                    target_lufs = -14.0
                integrated = loud["integrated"]
                if abs(integrated - target_lufs) > 3.0:
                    loudness_issues.append(
                        _issue(
                            "loudness",
                            "loudness_out_of_range",
                            WARN,
                            f"Integrated loudness {integrated:.1f} LUFS is outside {target_lufs:.0f} ± 3 LUFS.",
                        )
                    )
                if loud.get("true_peak", -99.0) > -0.5:
                    loudness_issues.append(
                        _issue(
                            "loudness",
                            "true_peak_high",
                            WARN,
                            f"True peak {loud['true_peak']:.1f} dBTP is above -0.5 dBTP.",
                        )
                    )
            mean_text = f"mean {stats.get('mean', 0):.1f} dB" if "mean" in stats else "audio present"
            add("audio", "Audio presence", audio_issues, f"Audio stream present ({mean_text})")
            loud_text = (
                f"{loud.get('integrated', 0):.1f} LUFS, true peak {loud.get('true_peak', 0):.1f} dBTP"
                if "integrated" in loud
                else "measured"
            )
            add("loudness", "Loudness", loudness_issues, loud_text)

    creative_report = _creative_report(project, final_path)

    # --- Summary ----------------------------------------------------------
    fail_count = sum(1 for item in issues if item["severity"] == FAIL)
    warn_count = sum(1 for item in issues if item["severity"] == WARN)
    score = max(0, min(100, 100 - fail_count * 12 - warn_count * 3))
    overall = "fail" if fail_count else ("warn" if warn_count else "pass")

    scene_results: dict[str, dict[str, Any]] = {}
    for scene in scenes:
        sid = str(scene.get("scene_id") or "?")
        scene_issues = [item for item in issues if item.get("scene_id") == sid]
        scene_results[sid] = {
            "status": _status(scene_issues),
            "issues": scene_issues,
            "fail_count": sum(1 for item in scene_issues if item["severity"] == FAIL),
            "warn_count": sum(1 for item in scene_issues if item["severity"] == WARN),
        }
    global_issues = [item for item in issues if not item.get("scene_id")]
    return {
        "status": overall,
        "score": score,
        "fail_count": fail_count,
        "warn_count": warn_count,
        "checks": checks,
        "issues": issues,
        "global_issues": global_issues,
        "scenes": scene_results,
        "failed_scenes": [sid for sid, result in scene_results.items() if result["status"] == FAIL],
        "video": video_meta if render and final_path.exists() else {},
        "creative_report": creative_report,
        "generated_at": now_iso(),
    }


def run_qa(project: dict[str, Any], progress: Any = None) -> dict[str, Any]:
    """Evaluate and persist QA state onto the project and each scene."""
    project_id = project["id"]
    store.set_stage(project_id, "qa", 15, "Running automated QA", status="qa")
    if progress:
        progress(15, "Running automated QA")
    summary = evaluate(project)
    summary["checked_at"] = time.time()

    def mutate(item: dict[str, Any]) -> None:
        for scene in item.get("scenes") or []:
            sid = str(scene.get("scene_id") or "?")
            result = summary["scenes"].get(sid) or {"status": "pass", "issues": [], "fail_count": 0, "warn_count": 0}
            scene["qa"] = {
                "status": result["status"],
                "issues": result["issues"],
                "fail_count": result["fail_count"],
                "warn_count": result["warn_count"],
                "checked_at": summary["generated_at"],
            }
        item["qa"] = summary
        item["status"] = "ready" if summary["status"] in {"pass", "warn"} else "qa_failed"
        item["stage"] = "qa"
        item["progress"] = 100
        item["stage_message"] = (
            f"QA {summary['status'].upper()} · {summary['score']}/100"
            + (f" · {summary['fail_count']} blocking issue(s)" if summary["fail_count"] else "")
        )

    store.update_project(project_id, mutate)
    store.log(
        project_id,
        "qa",
        f"QA {summary['status']}: score {summary['score']}, {summary['fail_count']} fail, {summary['warn_count']} warn"
        + (f", failed scenes: {', '.join(summary['failed_scenes'])}" if summary["failed_scenes"] else ""),
        "error" if summary["status"] == FAIL else ("warn" if summary["status"] == WARN else "info"),
        data={"checks": [{"id": c["id"], "status": c["status"]} for c in summary["checks"]]},
    )
    if progress:
        progress(100, f"QA {summary['status']}")
    return summary
