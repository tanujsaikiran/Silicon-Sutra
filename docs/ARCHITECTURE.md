# Silicon Sutra — Production Studio Architecture

## 1. Existing system audit

### What exists today

Silicon Sutra has a Python CLI and a project-based FastAPI/React production
studio. Projects remain JSON-backed; the studio adds research, script review,
storyboards, voice, timeline, rendering, QA, and export without replacing the
CLI workflow.

```
RSS / research ──► editorial planning (Gemini) ──► JSON project
                                                   │
Studio (React + TypeScript + Vite) ◄── FastAPI ────┤
                                                   ▼
             Pixabay / Pexels / local footage ─► scene visuals
             XTTS narration + Whisper timings ─► timeline
             Pillow graphics + sticker frames ─► FFmpeg scene parts
                                                   │
                                                   ▼
                                      assembly → QA → export
```

| Module | Responsibility |
| --- | --- |
| `studio/editorial.py` | Research-informed scripts and structured scene planning; validates scene visual metadata |
| `studio/visuals.py` | Pixabay/Pexels/local asset search, caching, selection, and attribution |
| `studio/stickers.py` | Controlled original illustration catalogue, Pydantic metadata, animation frames, sequences, and responsive placement |
| `studio/graphics.py` | Pillow-based editorial artwork, charts, maps, and explanatory diagrams |
| `studio/render_engine.py` | Per-scene FFmpeg composition, subtitles, animated overlays, and final assembly |
| `studio/qa.py` | Technical and creative quality checks, including sticker timing, visibility, relevance, and safe placement |
| `studio/server.py` | FastAPI project, job, media, sticker, voice, render, QA, and export endpoints |
| `studio/web/` | React production studio, including storyboard sticker controls and previews |
| `studio/store.py` | JSON project persistence, media paths, and project logs |
| `studio/voice.py` | XTTS voice generation and Whisper word timings |
| `main.py` | Preserved CLI orchestration for script, render, upload, voice, and all |

### Integrations

- **Gemini**: server-side research, script generation, and structured scene planning. Scene metadata uses validated catalogue IDs and animation enums; generated code is never accepted.
- **Pixabay / Pexels / local footage**: visual search and reusable media cache with attribution.
- **Voice**: Coqui XTTS v2 and Faster Whisper; existing voice identity and workflow remain unchanged.
- **Graphics and stickers**: original Pillow artwork, transparent cached frame sequences, and no required image-generation API.
- **FFmpeg**: scene composition, sticker overlays, subtitles, transitions, final assembly, and media probing.

Projects can be rendered in portrait (1080×1920) or landscape (1920×1080)
formats. The sticker renderer adapts size and safe-area placement to the
selected format. The existing video brand treatment remains in place; sticker
artwork and its Studio controls use the restrained Silicon Sutra illustration
palette.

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
    "visual_metadata": {
      "scene_id": "s1", "narration": "...",
      "narration_start": 0, "narration_end": 7.2,
      "topic_keywords": ["AI", "air traffic"], "primary_concept": "AI-assisted control",
      "sticker_category": "ai_ml", "sticker_id": "neural_network",
      "animation_type": "connection", "animation_duration": 1.2,
      "entrance_time": 0.3, "exit_time": 6.8,
      "screen_position": "upper_right", "visual_priority": "medium",
      "optional_label": "", "explanatory_purpose": "Show connected model nodes",
      "scale": 1.0, "sequence_id": "none", "enabled": true
    },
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
GET    /api/stickers                  # controlled catalogue and preview URLs
GET    /api/stickers/{sticker_id}/preview
POST   /api/projects/{pid}/scenes/{sid}/sticker/regenerate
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

Each scene also receives validated `visual_metadata`: narration timing,
keywords, concept, controlled sticker/category IDs, animation and sequence
enums, placement, scale, priority, optional label, and explanatory purpose.
The model may select only known local assets and behaviours; invalid choices
are normalized to a relevant catalogue fallback or no sticker.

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
- Optional scene stickers are rendered as cached transparent Pillow frame sequences and composited in the existing FFmpeg filter graph. Catalogue-backed animation behaviours and short explanatory sequences are used; no arbitrary generated code or paid image service is required.
- Sticker scale and placement adapt to portrait and landscape output. Controls and previews are available from the storyboard, including enable/disable, replacement, category/search, animation, sequence, placement, scale, and regeneration.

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
Sticker checks cover catalogue validity, relevance, rendered visibility,
safe-area placement, caption overlap, animation timing, and excessive use.
Scenes intentionally without stickers skip sticker-specific checks.

## 8. Dependencies added

- Backend: `fastapi`, `uvicorn`, `python-multipart` (already installed in this environment).
- Existing: `requests`, `Pillow`, `python-dotenv`, `feedparser`, Coqui TTS, faster-whisper, FFmpeg.
- Frontend: React 18, React Router, Vite, TypeScript. No UI framework; a custom design system.
- Sticker animation uses the existing Pillow and FFmpeg stack; no new renderer or paid provider is required.

## 9. Delivery status

The existing production studio and FFmpeg workflow were extended additively.
The topic-aware sticker catalogue, validated scene metadata, local animation
frames, FFmpeg overlays, storyboard controls/previews, and sticker QA checks
are implemented. The backend suite and frontend production build pass; a real
sticker scene was encoded and probed in both portrait and landscape formats.

## 10. Security

- `.env` is server-only and git-ignored. The frontend never receives key values.
- Config endpoint exposes only `has_*` flags and model names.
- All provider requests have timeouts and bounded retries.
- Download URLs are provider-controlled; files are size/type validated with `ffprobe`/Pillow before use.
- Uploaded/served media is restricted to the project/data directories.
- OAuth token files stay on the server.
