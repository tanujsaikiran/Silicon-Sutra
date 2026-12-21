# Silicon Sutra — Production Studio Architecture

## 1. Existing system audit

### What exists today

Silicon Sutra is a single-process Python CLI, not a web application.

```
RSS feeds (news.py)
      │
      ▼
scriptgen.py ── Gemini generateContent (JSON schema) ──► output/<date>/script.json
      │
      ▼
main.py render
      │
      ├── voice.py ── Coqui XTTS v2 (personal voice clone) ── Whisper word timings
      │
      └── render.py
            ├── Pixabay video search (keyword → tags → score → Gemini pick)
            ├── Pexels video search (fallback)
            ├── Pillow editorial template (fixed card + small viewport)
            ├── FFmpeg per-scene encode (Pillow PNG overlay + footage + captions)
            ├── audio_bed.py (synthesised pad + whooshes)
            └── FFmpeg xfade assembly + loudnorm
      │
      ▼
youtube_upload.py (optional OAuth upload)
```

| Module | Responsibility | Notes |
| --- | --- | --- |
| `config.py` | Env + paths + render constants | Loads `.env` with `override=True` |
| `news.py` | RSS fetch, dedupe, interleave | 5 feeds, 36-hour window, `seen.json` |
| `scriptgen.py` | Gemini prompts + JSON schemas + retries | 3 Shorts + 1 long script per day |
| `voice.py` | XTTS clone, reference cleanup, Whisper timings, cache | Voice identity is deliberately locked to `voices/Myyownvoice.mp3` |
| `render.py` | Stock search, scoring, Pillow template, FFmpeg scene/final render | 2,097 lines, tightly coupled |
| `audio_bed.py` | Procedural ambient pad + transition SFX | No external music licensing |
| `youtube_upload.py` | OAuth upload + upload log | Private by default |
| `main.py` | CLI orchestration | `script`, `render`, `upload`, `voice`, `all` |

There is **no frontend**, no HTTP API, no project database, no storyboard approval step, no quality gate, and no per-scene regeneration.

### Integrations

- **Gemini**: `generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent`, JSON response schema, key in `x-goog-api-key`. Used for script generation and one strict clip pick per scene.
- **Pixabay**: video search only (`/api/videos/`), cached 24h, downloads to `cache/`.
- **Pexels**: video search only, optional key.
- **Local footage**: `footage/` directory, filename keyword match.
- **Voice**: Coqui XTTS v2 with a cleaned 24 kHz reference; faster-whisper `base.en` for word timestamps; 24h+ voice cache keyed by text/mode/speed/reference mtime.
- **FFmpeg**: per-scene filter graph, xfade assembly, sidechain music ducking, loudnorm, thumbnail extraction.

### Root causes of poor visual selection and video quality

1. **Keyword-first visuals.** `scriptgen` emits a 2–3 word `keyword` such as `"radar screen display"`. Search and scoring use only that keyword plus a few derived two-word variants. The narration's actual subject, entities, and context are not used to construct queries.
2. **No entity model.** The script never records whether a scene is about a company, product, person, place, or event, so the search layer cannot distinguish "FAA radar room" from "airport stock" or avoid a fabricated likeness of a named person.
3. **No visual-type planning.** Every scene is treated as stock video. Charts, maps, product photos, diagrams, and illustrations are not planned, so abstract/statistical scenes fall back to unrelated B-roll or a text card.
4. **Search only videos.** Pixabay and Pexels **image** endpoints are never called. Real photographs, product shots, and portrait images are unavailable, which is a major quality loss for tech news.
5. **Tiny footage viewport.** Portrait scenes use a 948×560 (or 680×720) window inside a fixed editorial card. Most of the 1080×1920 frame is empty template, so the video reads as a slideshow of cards rather than full-bleed cinematic coverage.
6. **Fixed template, alternating themes.** Every scene uses the same card, grid, barcode, figure number, and headline position. Dark/light alternation breaks visual continuity. The reference reels are consistently dark, full-bleed, and motion-led.
7. **No camera motion.** Footage is scaled/cropped once. There is no Ken Burns push/pull, pan, tilt, or parallax. Static images are not used at all.
8. **Captions are pre-rendered PNGs.** Word-synced captions are generated as a PNG concat manifest, which is expensive, hard to style, and cannot reflow safely. There is no line-overflow validation.
9. **No motion graphics.** No animated statistics, maps, diagrams, split screens, or kinetic headlines. The only animation is the footage crop and a static card.
10. **Strict rejection → text cards.** When Gemini rejects all candidates, the renderer shows a "visual brief" card. This is honest but visually flat, and it happens often because the candidate pool is weak.
11. **No quality gate.** Nothing checks for missing/duplicate/irrelevant visuals, black frames, silence, A/V drift, subtitle overflow, or duration errors. Broken renders are discovered manually.
12. **No storyboard review.** The user cannot see or replace visuals before an expensive render. The only control is editing JSON.
13. **Weak audio polish.** Music is a fixed four-chord pad; ducking is present but coarse. There is no per-scene loudness consistency, noise reduction stage, or sentence-level pause control.
14. **No provenance UI.** Attribution is stored as a source badge for the news story, but stock asset author/license/page URL is not tracked or shown.
15. **Monolithic render module.** Search, scoring, layout, graphics, audio, and encoding are coupled in `render.py`, making iteration and testing risky.

## 2. Target architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  Silicon Sutra Studio (React + TypeScript + Vite)                   │
│  Dashboard · Create · Script · Storyboard · Media · Voice           │
│  Timeline · Preview · Export · Settings                             │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ /api (same origin, no keys in browser)
┌──────────────────────────────▼──────────────────────────────────────┐
│  FastAPI control plane (studio/server.py)                           │
│  projects · jobs · logs · settings · media · voice · render · QA    │
└───────┬───────────────┬────────────────┬───────────────┬────────────┘
        │               │                │               │
┌───────▼──────┐ ┌──────▼───────┐ ┌──────▼──────┐ ┌──────▼─────────┐
│ Editorial    │ │ Visual       │ │ Render      │ │ QA             │
│ Intelligence │ │ Intelligence │ │ Engine      │ │ Engine         │
│ (Gemini)     │ │ Engine       │ │ (FFmpeg +   │ │ (ffprobe +     │
│              │ │              │ │  Pillow +   │ │  ffmpeg +      │
│ research     │ │ Pixabay V/I  │ │  ASS +      │ │  audio/video   │
│ script       │ │ Pexels V/I   │ │  optional   │ │  analysis)     │
│ scenes       │ │ Local        │ │  Remotion)  │ │                │
│ fact audit   │ │ AI fallback  │ │             │ │                │
└──────────────┘ └──────┬───────┘ └──────┬──────┘ └────────────────┘
                        │                │
                 ┌──────▼───────┐ ┌──────▼─────────┐
                 │ Media cache  │ │ Voice engine   │
                 │ + index      │ │ XTTS + Whisper │
                 │ + attribution│ │ (unchanged ID) │
                 └──────────────┘ └────────────────┘
```

### Design principles

- **Server owns all secrets.** The frontend receives only booleans/status, never keys. All provider calls happen in Python.
- **Project is the unit of work.** Every stage writes into `data/projects/<id>/project.json` atomically; logs are append-only JSONL.
- **Review before spend.** Research → script → scene breakdown → visual search → storyboard approval → voice → timeline → render → QA → export.
- **Scene-level regeneration.** Voice, visual, render part, and QA result are stored per scene, so a failed scene can be replaced without redoing the whole production.
- **Provider abstraction + fallbacks.** Pixabay → Pexels → local → generated graphic. Every provider has timeouts, retries, caching, and attribution.
- **No fabricated news imagery.** Real people, products, companies, and events are never invented. For a named person the visual plan must explicitly say "no likeness"; the renderer uses contextual footage, a source-backed photo only if supplied, or a labelled graphic.
- **FFmpeg-first rendering.** Fast, deterministic, no browser dependency. Remotion is an optional motion-graphics layer for branded intros/outros/stat cards when Node and Chrome are available; the pipeline falls back to native graphics.
- **Preserve the clone.** `voice.py` remains the identity source. No provider substitution without explicit user action.

## 3. Data model

`data/projects/<id>/project.json`:

```jsonc
{
  "id": "p_ab12cd34",
  "topic": "FAA whistleblower says AI rollout is confusing air traffic controllers",
  "format": "reel",                 // reel | short | long
  "tone": "authoritative",
  "target_duration": 55,
  "status": "script_ready",         // draft → researching → script_ready → storyboard_ready → approved → voicing → timeline_ready → rendering → qa → ready | failed
  "stage": "script",
  "progress": 100,
  "research": {
    "summary": "...",
    "key_facts": [{ "fact": "...", "source_ref": "S1", "confidence": "reported" }],
    "entities": [{ "name": "...", "type": "company|person|product|location|event|technology" }],
    "unknowns": ["..."],
    "visual_constraints": ["No fabricated likeness of the whistleblower"],
    "sources": [{ "id": "S1", "title": "...", "url": "...", "publisher": "..." }]
  },
  "script": { "title": "...", "description": "...", "tags": ["..."], "audit": {...} },
  "scenes": [{
    "scene_id": "s1",
    "index": 0,
    "narration": "...",
    "start_time": 0, "end_time": 7.2,
    "visual_description": "Wide shot of an air traffic control room with radar screens",
    "primary_search_query": "air traffic control radar room",
    "alternative_search_queries": ["flight radar screen", "airport control tower interior"],
    "visual_type": "stock_video",   // stock_video | photograph | chart | map | illustration | motion_graphic | split_screen
    "keywords": ["radar", "air traffic", "control room"],
    "camera_motion": "slow_push",   // slow_push | slow_pull | pan_left | pan_right | tilt_up | tilt_down | static
    "transition": "fade",
    "caption": "AI in the control room",
    "emphasis_words": ["confused"],
    "factual_visual_requirements": "Generic FAA-style radar room; do not depict a real named controller.",
    "source_refs": ["S1"],
    "visual": {
      "selected": { "asset_id": "...", "provider": "pixabay", "kind": "video", "...": "..." },
      "alternatives": [],
      "score": { "total": 82, "semantic": 88, "subject": 80, "quality": 76, "aspect": 100, "diversity": 90 },
      "search_status": "ready"
    },
    "voice": { "path": "audio/s1.wav", "duration": 7.2, "words": [...] },
    "render": { "part": "render/parts/s001.mp4", "duration": 7.2, "caption_overflow": false },
    "qa": { "status": "pass", "issues": [] }
  }],
  "voice": { "engine": "xtts", "identity": "Myyownvoice", "speed": 1.06 },
  "timeline": { "fps": 30, "width": 1080, "height": 1920, "total_duration": 58.4, "scenes": [...] },
  "render": { "path": "render/final.mp4", "thumbnail": "render/thumb.jpg", "status": "done" },
  "qa": { "status": "pass", "score": 94, "checks": [...] }
}
```

Asset object:

```jsonc
{
  "asset_id": "pixabay:video:12345",
  "provider": "pixabay",            // pixabay | pexels | local | silicon_sutra | gemini
  "kind": "video",                 // video | image | graphic
  "title": "air traffic control radar room",
  "tags": ["radar", "control room", "aviation"],
  "preview_url": "https://...",
  "download_url": "https://...",
  "local_path": "data/media/pixabay/12345.mp4",
  "width": 1080, "height": 1920, "duration": 12.0,
  "attribution": {
    "author": "Jane Doe",
    "page_url": "https://pixabay.com/videos/id-12345/",
    "license": "Pixabay Content License"
  },
  "score": { "total": 82, "reasons": ["portrait 9:16", "primary tags match", "HD"] }
}
```

## 4. API surface

```
GET    /api/health
GET    /api/config                     # key presence only, never key values
GET    /api/dashboard
GET    /api/projects
POST   /api/projects                   # topic, format, tone, target_duration, sources
GET    /api/projects/{pid}
PATCH  /api/projects/{pid}
DELETE /api/projects/{pid}
POST   /api/projects/{pid}/research
POST   /api/projects/{pid}/script
POST   /api/projects/{pid}/script/audit
POST   /api/projects/{pid}/script/regenerate
PATCH  /api/projects/{pid}/scenes/{sid}
POST   /api/projects/{pid}/scenes/{sid}/regenerate
POST   /api/projects/{pid}/scenes/{sid}/visuals/search
POST   /api/projects/{pid}/scenes/{sid}/visuals/select
POST   /api/projects/{pid}/visuals/search-all
POST   /api/projects/{pid}/approve
POST   /api/projects/{pid}/voice
POST   /api/projects/{pid}/timeline
POST   /api/projects/{pid}/render
POST   /api/projects/{pid}/qa/regenerate
GET    /api/projects/{pid}/qa
GET    /api/projects/{pid}/logs
GET    /api/projects/{pid}/file/{kind}  # video | thumb | scene | audio | preview
GET    /api/media
GET    /api/media/{asset_id}/file
GET    /api/voices
POST   /api/voices/preview
GET    /api/settings
PUT    /api/settings
GET    /api/jobs/{job_id}
```

Long operations return a job and update project stage/progress. The UI polls the project; one heavy worker serialises voice/render to protect CPU.

## 5. Editorial contract

Every scene must contain:

`scene_id`, `narration`, `start_time`, `end_time`, `visual_description`,
`primary_search_query`, `alternative_search_queries`, `visual_type`, `keywords`,
`camera_motion`, `transition`, `caption`, `emphasis_words`,
`factual_visual_requirements`.

The prompt requires:

- Facts only from supplied research, with uncertainty labelled.
- A precise, filmable visual description (subject + action + setting + shot).
- 1 primary and 2–3 alternative search queries that describe what the camera sees, not abstract concepts.
- A visual type chosen deliberately; charts only when source-backed numbers exist; maps only for real locations.
- No fabricated likeness of named people; no invented event photography.
- A short mobile-safe caption (≤ 42 chars) and 1–3 emphasis words present in the narration.

A second Gemini pass audits each narration against the research and flags unsupported claims and risky visual requests. The storyboard shows the audit.

## 6. Rendering contract

- Default 1080×1920, 30 fps, H.264 high, yuv420p, faststart, AAC 192 kbps.
- Full-bleed media with Ken Burns push/pull/pan/tilt; no fixed card window.
- A restrained, temporally smoothed FFmpeg RGB normalization pass precedes the
  consistent contrast/saturation grade to reduce exposure and white-balance
  differences without aggressive correction.
- One consistent dark navy/cyan/yellow brand system.
- Animated headline in the upper safe area; 3–4-word caption chunks at the lower safe area, active word in yellow.
- Source credit and asset attribution in small type; scene counter; thin progress bar.
- Scene transitions use scene intent, vary repeated adjacent fades/slides, and
  remain limited to short fade/slide overlaps or deliberate hard cuts.
- Branded 2.5 s intro and 3 s outro.
- Music bed sidechain-ducked under narration; voice tails are eased at scene
  edges; −14 LUFS integrated, −1 dBTP with a final limiter.
- ASS subtitles with measured line widths; no overflow.
- Optional split-screen, animated stat, location card, and tech-diagram layouts for planned visual types.

## 7. Quality gate

Technical checks cover missing/irrelevant/duplicate visuals, source resolution
and attribution, aspect ratio, A/V drift, subtitle overflow, black frames,
missing/silent audio, loudness, frame rate and duration. A separate creative
report checks low-scoring and core-subject-mismatched visuals, repeated stock
visuals across non-adjacent scenes, long static intervals, scene pacing, caption
font size and rendered
subtitle-region contrast, and measures
the narration/music stems across all scenes. It also samples scene frames for
large exposure or colour-cast jumps across cuts; these are review warnings,
not automatic corrections, so intentional changes in scene lighting remain
under editorial control. Word timings are checked for unusually long pauses,
with a wider allowance after sentence-ending punctuation. Each issue carries
severity and `scene_id` where possible. Failed scenes can be
regenerated and the final is reassembled without re-voicing the whole project.

## 8. Dependencies added

- Backend: `fastapi`, `uvicorn`, `python-multipart` (already installed in this environment).
- Existing: `requests`, `Pillow`, `python-dotenv`, `feedparser`, Coqui TTS, faster-whisper, FFmpeg.
- Frontend: React 18, React Router, Vite, TypeScript. No UI framework; a custom design system.
- Optional: Remotion + Node/Chrome for premium motion graphics; disabled automatically when unavailable.

## 9. Delivery plan

1. **Foundation** — config, project store, job manager, logs, FastAPI skeleton, health/config.
2. **Editorial intelligence** — research, structured script, validation, fact audit, scene regeneration.
3. **Visual intelligence** — Pixabay/Pexels video+image, local, generated fallback, scoring, Gemini rerank, cache, attribution, alternatives.
4. **Render engine v2** — ASS captions/headlines, full-bleed motion, graphics, intro/outro, audio mix, assembly.
5. **QA engine** — automated checks + scene-level retry.
6. **Studio UI** — 10 screens, responsive dark navy design, live progress.
7. **Verification** — unit tests, API smoke test, real end-to-end render, frame inspection, QA report.

## 10. Security

- `.env` is server-only and git-ignored. The frontend never receives key values.
- Config endpoint exposes only `has_*` flags and model names.
- All provider requests have timeouts and bounded retries.
- Download URLs are provider-controlled; files are size/type validated with `ffprobe`/Pillow before use.
- Uploaded/served media is restricted to the project/data directories.
- OAuth token files stay on the server.
