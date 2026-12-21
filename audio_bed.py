"""Clean, subtle generated music/SFX beds so renders stay self-contained."""

from __future__ import annotations

import array
import math
import random
import wave
from pathlib import Path


SR = 48000


def _write_wav(path: Path, samples: array.array) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(samples.tobytes())


def _lowpass_inplace(samples: list[float] | array.array, alpha: float = 0.08) -> None:
    state = 0.0
    for index in range(len(samples)):
        state += alpha * (samples[index] - state)
        samples[index] = state


def _highpass_inplace(samples: list[float] | array.array, alpha: float = 0.99) -> None:
    prev_x = 0.0
    prev_y = 0.0
    for index in range(len(samples)):
        x = samples[index]
        y = alpha * (prev_y + x - prev_x)
        prev_x = x
        prev_y = y
        samples[index] = y


def build_music(path: Path, duration: float) -> None:
    """A warm, quiet 48kHz ambient tech pad with smooth crossfaded chords and no aliasing."""
    n = max(1, int(duration * SR))
    out = array.array("f", bytes(4 * n))
    # D minor -> Bb major -> F major -> C major, soft airy voicings.
    chords = [
        (146.83, 220.00, 261.63),
        (116.54, 174.61, 220.00),
        (130.81, 174.61, 220.00),
        (130.81, 196.00, 246.94),
    ]
    chord_seconds = 8.0
    fade_seconds = 2.0
    fade_samples = int(fade_seconds * SR)
    chord_samples = int(chord_seconds * SR)

    position = 0
    chord_index = 0
    while position < n:
        freqs = chords[chord_index % len(chords)]
        start_idx = position
        end_idx = min(n, position + chord_samples + fade_samples)
        span = max(1, end_idx - start_idx)
        for index in range(start_idx, end_idx):
            local = index - start_idx
            t = index / SR
            env = 1.0
            if local < fade_samples:
                env = 0.5 * (1.0 - math.cos(math.pi * local / max(1, fade_samples)))
            if local > span - fade_samples:
                rem = span - local
                env = min(env, 0.5 * (1.0 - math.cos(math.pi * rem / max(1, fade_samples))))
            value = 0.0
            for partial, freq in enumerate(freqs):
                amp = 0.38 / (1.0 + partial * 0.55)
                # Gentle detuned pair + warm sub-octave for documentary bed depth.
                value += (
                    math.sin(math.tau * freq * t)
                    + 0.35 * math.sin(math.tau * (freq * 1.003) * t)
                    + 0.14 * math.sin(math.tau * (freq * 0.5) * t)
                ) * amp
            # Subtle slow pulse so the bed feels alive underneath voiceover.
            pulse = 0.88 + 0.12 * math.sin(math.tau * t / 4.0)
            out[index] += value * env * pulse
        position += chord_samples
        chord_index += 1

    # Soft master fade-in/fade-out.
    master_fade = min(n // 4, int(1.2 * SR))
    for i in range(master_fade):
        w = 0.5 * (1.0 - math.cos(math.pi * i / max(1, master_fade)))
        out[i] *= w
        out[n - 1 - i] *= w

    # Gentle high-pass + low-pass to remove sub-rumble and keep speech midrange clear.
    _highpass_inplace(out, alpha=0.992)
    _lowpass_inplace(out, alpha=0.075)

    peak = max(1e-5, max(abs(sample) for sample in out))
    scale = 0.25 / peak
    pcm = array.array("h", bytes(2 * n))
    for index, sample in enumerate(out):
        pcm[index] = int(max(-1.0, min(1.0, sample * scale)) * 32767)
    _write_wav(path, pcm)


def build_sfx(
    path: Path,
    duration: float,
    boundaries: list[float],
    *,
    chapter_times: list[float] | None = None,
    chart_times: list[float] | None = None,
) -> None:
    """Subtle air-whoosh transition cues, chapter chimes, and soft data-pop SFX."""
    n = max(1, int(duration * SR))
    out = array.array("f", bytes(4 * n))
    rng = random.Random(7)
    whoosh_len = int(0.38 * SR)
    for boundary in boundaries:
        if boundary <= 0 or boundary >= duration:
            continue
        start = int(max(0.0, boundary - 0.12) * SR)
        end = min(n, start + whoosh_len)
        span = max(1, end - start)
        state = 0.0
        for index in range(start, end):
            pos = (index - start) / span
            env = math.sin(math.pi * pos) ** 1.8
            alpha = 0.02 + 0.08 * pos
            state += alpha * (rng.uniform(-1.0, 1.0) - state)
            thump = math.sin(math.tau * (108.0 - 52.0 * pos) * (index - start) / SR) * (1.0 - pos)
            out[index] += (state * 0.65 + thump * 0.26) * env

    # Subtle harmonic chime at chapter introductions.
    chime_len = int(0.85 * SR)
    for moment in chapter_times or []:
        if moment <= 0 or moment >= duration:
            continue
        start = int(moment * SR)
        end = min(n, start + chime_len)
        span = max(1, end - start)
        for index in range(start, end):
            pos = (index - start) / span
            t = (index - start) / SR
            env = min(1.0, pos * 18.0) * ((1.0 - pos) ** 2.2)
            tone = 0.6 * math.sin(math.tau * 587.33 * t) + 0.4 * math.sin(math.tau * 880.0 * t)
            out[index] += tone * env * 0.55

    # Soft muted pop when animated charts/maps/diagrams enter.
    pop_len = int(0.14 * SR)
    for moment in chart_times or []:
        if moment <= 0 or moment >= duration:
            continue
        start = int(moment * SR)
        end = min(n, start + pop_len)
        span = max(1, end - start)
        for index in range(start, end):
            pos = (index - start) / span
            t = (index - start) / SR
            env = math.sin(math.pi * pos) * (1.0 - pos * 0.5)
            freq = 420.0 + 180.0 * pos
            out[index] += math.sin(math.tau * freq * t) * env * 0.35

    peak = max(1e-5, max(abs(sample) for sample in out))
    scale = 0.42 / peak
    pcm = array.array("h", bytes(2 * n))
    for index, sample in enumerate(out):
        pcm[index] = int(max(-1.0, min(1.0, sample * scale)) * 32767)
    _write_wav(path, pcm)
