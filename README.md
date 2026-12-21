# AI Tech News Channel

A Python pipeline for collecting recent technology news, drafting scripts with
Gemini, rendering narrated videos, and optionally uploading them to YouTube.
Generated scripts are saved for a human fact-check and edit before rendering.

## Requirements

- Python 3.11 or newer
- FFmpeg (including `ffprobe`) on `PATH`
- A Gemini API key for script generation
- Optional: a Pixabay API key for stock footage (Pexels is a fallback)
- Optional: your own licensed clips in `footage/`
- Optional: a YouTube Data API OAuth desktop client for uploads

## Setup

```bash
python -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows, activate the environment with `venv\Scripts\activate` instead.

All rendered narration uses the personal recording at
`voices/Myyownvoice.mp3`; rendering stops with an error if that recording or
XTTS is unavailable rather than switching to another voice. XTTS v2 requires
`COQUI_TOS_AGREED=1` after review and acceptance of the Coqui model license.
Run `python main.py voice --voice-test "Test line"` to verify the voice.

Add your Gemini API key to `.env`. Pixabay is the first stock-footage source;
Pexels is optional. You can also add your own licensed `.mp4`, `.mov`, `.mkv`,
or `.webm` clips under `footage/`. Set `STOCK_SOURCES` to choose source order,
for example `local,pixabay,pexels`. If none are available, videos use a
generated background. Search results are cached for 24 hours and downloaded
clips are reused from `cache/`. Never commit `.env`, OAuth credentials, or
licensed footage.

## Production Studio

The web studio provides a project-based workflow for research, script review,
storyboards, voice generation, timeline editing, rendering, automated quality
checks, and export. It uses the same server-side API credentials and personal
voice configuration as the CLI.

After installing the Python requirements, build the frontend and start the
local server:

```bash
cd studio/web
npm install
npm run typecheck
npm run build
cd ../..
python -m studio.server
```

Open `http://127.0.0.1:8000`. Configure Gemini and any optional visual providers
in `.env`; credentials remain on the server. Review and approve the storyboard
before voice generation or rendering. Automated QA must pass before export.
Exports are prepared locally by default. YouTube upload is only attempted when
you explicitly enable upload in the export screen and have configured OAuth;
the default visibility is private.

The storyboard includes an optional animated-illustration library for AI,
hardware, cloud, security, robotics, consumer technology, business, and the
Silicon Sutra robot mascot. Search or filter the catalogue, choose an
animation/sequence and safe-area position, adjust scale, preview the scene, or
regenerate a relevant illustration. Original transparent sticker frames are
cached locally and composited by the existing FFmpeg renderer; no image
generation API is required. Sticker-free scenes remain supported. Sticker
placement adapts to portrait and landscape output, and QA checks enabled
stickers for relevance, rendering, timing, placement, and caption overlap.

The Create screen defaults to a four-video package: three distinct current-news
Shorts (each capped at 60 seconds) and one longer multi-story roundup. Choose
“1 video” to create a single video instead. While a project is running, use
“Stop project” in the progress banner; the current operation finishes before
the remaining pipeline is cancelled.

For YouTube uploads, enable YouTube Data API v3 in a Google Cloud project, create
an OAuth client for a desktop application, and save its downloaded JSON as
`client_secret.json` in this folder. The first upload opens a browser to
authorize the channel. Videos are private by default; change `YT_PRIVACY` only
after reviewing your scripts and rendered output.

The Export & Publish screen can also submit browser uploads to the selected
Instagram, YouTube, and Rumble accounts. Select Google Chrome and install
Playwright with `python -m pip install playwright`, or select Safari and install
the project requirements. For Safari, run `safaridriver --enable` once, then
enable Develop > Allow Remote Automation in Safari settings. On first use,
sign in to each service in the selected browser when prompted. Clicking the
upload button submits to every selected service. YouTube uses the selected
privacy setting; Instagram and Rumble use the visibility and publishing
settings of the signed-in accounts.

## Daily workflow

```bash
python main.py script
```

Review `output/<today>/script.json`: verify every claim against the included
source links and edit the narration as needed. Then render and, if desired,
upload:

```bash
python main.py render
python main.py upload
```

`python main.py all` runs all three stages without pausing, and should only be
used after testing the workflow. Generated files are grouped by date under
`output/`. The script step will not overwrite an existing script for that day.

## Editorial video style

Scripts are written as original explainers: they distinguish reported facts from
context, explain who is affected and why a change matters, and avoid filling
gaps with unsupported claims. Review the source links and any on-screen
callouts before publishing. Rendered scenes use an original dark editorial card
with a concise headline, chapter label, context, optional source-backed metric,
publisher attribution, narration captions, and subtle moving-footage crops.
The Studio renderer also uses scene-aware fade/slide transitions, a restrained
smoothed colour normalization pass, and smoother narration tails. Its separate
creative QA report checks visual relevance (including explicit core-subject
mismatches) and repeated stock visuals across
the storyboard, long static
intervals, scenes exceeding a 12-second pacing target, caption sizing and
rendered contrast, scene-to-scene exposure and colour-cast jumps, narration
pause rhythm, and narration/music balance across the scene stems. Relevant
scenes can also identify researched
products, companies, people, or technologies with a restrained animated lower
third. Prepared export packages include both `metadata.json` and a separate
downloadable `creative_quality.json` report alongside the MP4.
The visual direction takes broad cues from editorial tech explainers rather than
reproducing another creator's exact artwork or layout. The referenced Instagram
reel videos could not be played during analysis, so their editing rhythm was not
verified; the visual direction was based on accessible post/profile imagery.

To schedule script generation on Windows, use Task Scheduler to run
`run_daily.bat`. On macOS or Linux, schedule `python /path/to/project/main.py
script` with your preferred scheduler after configuring the environment.

## Configuration

| Variable | Purpose | Default |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini API key for scripts | unset |
| `GEMINI_MODEL` | Gemini model name | `gemini-3.5-flash-lite` |
| `PIXABAY_API_KEY` | Pixabay video search API key | unset |
| `PEXELS_API_KEY` | Optional fallback video search API key | unset |
| `STOCK_SOURCES` | Comma-separated footage source order | `pixabay,pexels,local` |
| `VOICE_MODE` | Personal voice synthesis mode: `clone` or `blend` | `clone` |
| `COQUI_TOS_AGREED` | Set to `1` only after accepting the Coqui XTTS license | unset |
| `CHANNEL_NAME` | Channel name shown in videos | `Tech Byte Daily` |
| `YT_PRIVACY` | YouTube upload visibility | `private` |
| `FONT_PATH` | Optional path to a bold TrueType font | platform default |

## Troubleshooting

- **FFmpeg not found:** install FFmpeg and ensure both `ffmpeg` and `ffprobe`
  are available on `PATH`.
- **Gemini errors:** check `GEMINI_API_KEY` and confirm `GEMINI_MODEL` is
  available to your API key.
- **No fresh stories:** try again later; RSS feeds are filtered to recent
  articles not already listed in `seen.json`.
- **Stock footage unavailable:** verify the configured Pixabay/Pexels key and
  source order, or add licensed clips to `footage/`; the renderer falls back to
  a plain background if no clips are available.
- **OAuth upload errors:** verify the OAuth client is a desktop application and
  that YouTube Data API v3 is enabled for its Google Cloud project.
