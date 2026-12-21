"""Synthesize narration exclusively from the bundled personal voice reference.

XTTS v2 is distributed under the Coqui Public Model License, which is
non-commercial; set COQUI_TOS_AGREED=1 only if you accept that license.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from config import CACHE, TTS_SPEED, VOICE_MODE, VOICES_DIR


class VoiceError(RuntimeError):
    pass


@dataclass
class WordTiming:
    start: float
    end: float
    word: str

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass
class VoiceResult:
    path: Path
    words: list[WordTiming]
    duration: float
    engine: str


_xtts = None
_xtts_error: str | None = None
_engine_mode = VOICE_MODE


def set_engine_mode(mode: str) -> None:
    global _engine_mode
    _engine_mode = mode.strip().lower()


def engine_mode() -> str:
    return _engine_mode


def probe_duration(path: Path) -> float:
    return _probe_duration(path)


def _run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise VoiceError(f"Command failed: {' '.join(command[:3])}\n{result.stderr[-1200:]}")
    return result.stdout


def _probe_duration(path: Path) -> float:
    output = _run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", str(path),
        ]
    )
    try:
        return float(output.strip())
    except ValueError as exc:
        raise VoiceError(f"Could not read duration for {path}") from exc


def _transcribe_words(audio: Path) -> list[WordTiming] | None:
    """Run Whisper in a subprocess so it cannot crash the torch process."""
    helper = Path(__file__).with_name("_transcribe_words.py")
    try:
        result = subprocess.run(
            [sys.executable, str(helper), str(audio)],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if result.returncode != 0:
            print(f"  | word timing transcription failed: {result.stderr[-500:]}")
            return None
        data = json.loads(result.stdout)
        return [WordTiming(item["start"], item["end"], item["word"]) for item in data]
    except Exception as exc:
        print(f"  | word timing transcription failed: {exc}")
        return None


def _load_xtts():
    global _xtts, _xtts_error
    if _xtts is not None:
        return _xtts
    if _xtts_error:
        return None
    if os.getenv("COQUI_TOS_AGREED") != "1":
        _xtts_error = "COQUI_TOS_AGREED is not set"
        return None
    try:
        from TTS.api import TTS

        _xtts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
        return _xtts
    except Exception as exc:  # pragma: no cover - optional dependency
        _xtts_error = str(exc)
        return None


def _speech_intervals(audio: Path) -> list[tuple[float, float]]:
    """Find speech intervals using ffmpeg's silencedetect."""
    try:
        output = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-i", str(audio),
                "-af", "silencedetect=noise=-35dB:d=0.45", "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise VoiceError(str(exc)) from exc
    starts: list[float] = []
    ends: list[float] = []
    for line in output.stderr.splitlines():
        match = re.search(r"silence_start: ([0-9.]+)", line)
        if match:
            starts.append(float(match.group(1)))
        match = re.search(r"silence_end: ([0-9.]+)", line)
        if match:
            ends.append(float(match.group(1)))
    if not starts:
        return []
    intervals: list[tuple[float, float]] = []
    for index, start in enumerate(starts):
        end = ends[index] if index < len(ends) else None
        if end is None:
            continue
        if end - start >= 0.45:
            intervals.append((start, end))
    # Merge adjacent/overlapping intervals.
    merged: list[tuple[float, float]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1] + 0.2:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _choose_reference_segment(video: Path, destination: Path, seconds: float = 14.0) -> Path:
    duration = _probe_duration(video)
    if duration <= 2:
        raise VoiceError(f"Reference video is too short: {video}")
    with tempfile.TemporaryDirectory(prefix="voice-ref-") as tmp:
        audio = Path(tmp) / "audio.wav"
        _run(
            [
                "ffmpeg", "-v", "error", "-y", "-i", str(video),
                "-vn", "-ac", "1", "-ar", "16000", str(audio),
            ]
        )
        intervals = _speech_intervals(audio)
        if intervals:
            # Prefer a continuous 8-20s chunk with the most speech.
            best: tuple[float, float] | None = None
            best_score = -1.0
            for start, end in intervals:
                length = end - start
                if length < 6:
                    continue
                score = min(length, 20.0)
                if best is None or score > best_score:
                    best, best_score = (start, end), score
            if best is None:
                best = max(intervals, key=lambda item: item[1] - item[0])
            start, end = best
            if end - start > seconds:
                start = max(0.0, end - seconds)
            elif end - start < 8:
                start = max(0.0, start - (8 - (end - start)) / 2)
        else:
            start = max(0.0, duration * 0.2)
            end = min(duration, start + seconds)
        start = max(0.0, start)
        duration = min(end - start, seconds)
        if duration < 4:
            start = max(0.0, duration / 2)
            duration = min(duration, 4)
        _run(
            [
                "ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}",
                "-t", f"{duration:.3f}", "-i", str(video),
                "-vn", "-ac", "1", "-ar", "24000",
                "-af", "highpass=f=80,loudnorm=I=-20:TP=-2",
                str(destination),
            ]
        )
    return destination


def ensure_reference_voices(force: bool = False) -> list[Path]:
    """Prepare and return the sole permitted voice reference."""
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    source = VOICES_DIR / "Myyownvoice.mp3"
    if not source.is_file():
        raise VoiceError(f"Personal voice reference not found: {source}")
    target = VOICES_DIR / "ref_Myyownvoice_clean.wav"
    if force or not target.exists() or target.stat().st_mtime < source.stat().st_mtime:
        print(f"  | preparing personal voice: {source.name}")
        _run([
            "ffmpeg", "-v", "error", "-y", "-i", str(source),
            "-vn", "-ac", "1", "-ar", "24000",
            "-af", "highpass=f=70,lowpass=f=12000,afftdn=nf=-25,acompressor=threshold=-18dB:ratio=3:attack=20:release=180,loudnorm=I=-18:TP=-2",
            str(target),
        ])
    return [target]


def _normalize_word(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower()) if word else ""


def _words(text: str) -> list[str]:
    return text.split()


def _map_word_timings(
    input_words: list[str], transcribed: list[WordTiming], duration: float
) -> list[WordTiming]:
    import difflib

    if not transcribed:
        return _estimate_word_timings(input_words, duration)
    source = [_normalize_word(word) for word in input_words]
    target = [_normalize_word(word.word) for word in transcribed]
    matcher = difflib.SequenceMatcher(a=source, b=target, autojunk=False)
    mapped: list[WordTiming | None] = [None] * len(input_words)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in {"equal", "replace"} and i2 > i1 and j2 > j1:
            count = min(i2 - i1, j2 - j1)
            for offset in range(count):
                mapped[i1 + offset] = transcribed[j1 + offset]
        elif tag == "delete" and i2 > i1:
            # A word the recognizer dropped: borrow the following timing.
            follow = transcribed[j1] if j1 < len(transcribed) else None
            for offset in range(i2 - i1):
                mapped[i1 + offset] = follow
        elif tag == "insert" and j2 > j1:
            continue
    if sum(item is not None for item in mapped) < max(3, len(input_words) * 0.5):
        return _estimate_word_timings(input_words, duration)
    result: list[WordTiming] = []
    previous_end = 0.0
    for index, item in enumerate(mapped):
        if item is None:
            # Fill gaps between mapped words.
            if index + 1 < len(mapped) and mapped[index + 1] is not None:
                nxt = mapped[index + 1]
                item = WordTiming(max(previous_end, nxt.start - 0.2), nxt.start, input_words[index])
            else:
                item = WordTiming(previous_end, min(duration, previous_end + 0.3), input_words[index])
        start = max(previous_end, min(item.start, item.end - 0.05))
        end = max(start + 0.08, min(duration, item.end))
        result.append(WordTiming(start, end, input_words[index]))
        previous_end = end
    return result


def _estimate_word_timings(words: list[str], duration: float) -> list[WordTiming]:
    if not words or duration <= 0:
        return []
    weights = []
    for index, word in enumerate(words):
        weight = max(1.0, len(word)) * (1.35 if re.search(r"[.!?]$", word) else 1.0)
        if index and re.search(r"[.!?]$", words[index - 1]):
            weight += 1.6
        weights.append(weight)
    total_weight = sum(weights) or 1.0
    cursor = 0.0
    result: list[WordTiming] = []
    for word, weight in zip(words, weights):
        start = cursor
        cursor += duration * (weight / total_weight)
        result.append(WordTiming(start, min(duration, cursor), word))
    return result


_PRONUNCIATION_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"₹\s*(\d)"), r"\1 rupees "),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*nm\b", re.I), r"\1 nanometer"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*GHz\b"), r"\1 gigahertz"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*MHz\b"), r"\1 megahertz"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*TDP\b"), r"\1 watts TDP"),
    (re.compile(r"\b(\d+(?:\.\d+)?)\s*%"), r"\1 percent"),
    (re.compile(r"\s*—\s*"), ", "),
    (re.compile(r"\s{2,}"), " "),
]


def prepare_tts_text(text: str) -> str:
    """Normalize symbols and tech units so narration sounds natural when spoken."""
    spoken = str(text or "").strip()
    for pattern, replacement in _PRONUNCIATION_REPLACEMENTS:
        spoken = pattern.sub(replacement, spoken)
    return spoken.strip()


def _synth_xtts(
    text: str, destination: Path, speed: float, refs: list[Path]
) -> tuple[list[WordTiming], str]:
    model = _load_xtts()
    if model is None:
        raise VoiceError(_xtts_error or "XTTS is unavailable")
    spoken = prepare_tts_text(text)
    try:
        model.tts_to_file(
            text=spoken,
            file_path=str(destination),
            speaker_wav=[str(path) for path in refs],
            language="en",
            speed=speed,
        )
    except Exception as exc:
        raise VoiceError(f"XTTS failed: {exc}") from exc
    return [], "xtts"


def _cache_key(text: str, mode: str, refs: list[Path], speed: float) -> str:
    digest = hashlib.sha256()
    digest.update(b"v2-wb")
    digest.update(text.encode("utf-8"))
    digest.update(mode.encode("utf-8"))
    digest.update(f"{speed:.4f}".encode("utf-8"))
    for path in refs:
        digest.update(str(path).encode("utf-8"))
        digest.update(path.stat().st_mtime_ns.to_bytes(8, "little"))
    return digest.hexdigest()[:24]


def synth_scene(
    text: str,
    destination: Path,
    mode: str | None = None,
    speed: float | None = None,
) -> VoiceResult:
    """Synthesize one scene's narration and return word timings."""
    mode = (mode or _engine_mode).strip().lower()
    speed = TTS_SPEED if speed is None else speed
    if mode not in {"clone", "blend"}:
        raise VoiceError(f"Unknown VOICE_MODE: {mode}")
    refs = ensure_reference_voices()

    cache_dir = CACHE / "voice"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = _cache_key(text, mode, refs, speed)
    cached_audio = cache_dir / f"{key}.wav"
    cached_meta = cache_dir / f"{key}.json"
    if cached_audio.exists() and cached_meta.exists():
        meta = json.loads(cached_meta.read_text(encoding="utf-8"))
        if meta.get("engine") != "xtts":
            cached_audio.unlink()
            cached_meta.unlink()
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached_audio, destination)
            words = [WordTiming(**item) for item in meta["words"]]
            return VoiceResult(destination, words, meta["duration"], meta["engine"])

    destination.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    words, engine = _synth_xtts(text, destination, speed, refs)
    duration = _probe_duration(destination)
    if engine == "xtts":
        processed = destination.with_suffix(".norm.wav")
        _run(
            [
                "ffmpeg", "-v", "error", "-y", "-i", str(destination),
                "-af", "highpass=f=70,loudnorm=I=-18:TP=-2",
                str(processed),
            ]
        )
        processed.replace(destination)
        words = _map_word_timings(
            _words(text), _transcribe_words(destination), duration
        )
    meta = {
        "words": [
            {"start": item.start, "end": item.end, "word": item.word}
            for item in words
        ],
        "duration": duration,
        "engine": engine,
    }
    cached_audio.write_bytes(destination.read_bytes())
    cached_meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"  | voice: {engine} ({duration:.1f}s, {time.time() - started:.1f}s)")
    return VoiceResult(destination, words, duration, engine)


def synthesize_test(text: str, output: Path, mode: str | None = None) -> VoiceResult:
    return synth_scene(text, output, mode=mode)


def estimate_duration(text: str, words_per_second: float = 2.8) -> float:
    return len(text.split()) / max(0.5, words_per_second)