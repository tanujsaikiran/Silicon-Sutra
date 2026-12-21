import os
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env", override=True)

OUT = BASE / "output"
CACHE = BASE / "cache"
CACHE.mkdir(exist_ok=True)
FOOTAGE_DIR = BASE / "footage"
OUT.mkdir(exist_ok=True)
FOOTAGE_DIR.mkdir(exist_ok=True)
VOICES_DIR = BASE / "voices"
VOICES_DIR.mkdir(exist_ok=True)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
# Optional image-generation model (e.g. a Gemini image-capable model). Left empty
# by default; the visual engine falls back to original branded graphics.
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
STOCK_SOURCES = [
    source.strip().lower()
    for source in os.getenv("STOCK_SOURCES", "pixabay,pexels,local").split(",")
    if source.strip()
]
VOICE_MODE = os.getenv("VOICE_MODE", "clone").strip().lower()
TTS_SPEED = float(os.getenv("TTS_SPEED", "1.06"))
MUSIC_BED = os.getenv("MUSIC_BED", "1").strip().lower() not in {"0", "false", "no"}
RENDER_FPS = int(os.getenv("RENDER_FPS", "30"))
RENDER_CRF = os.getenv("RENDER_CRF", "20")
RENDER_PRESET = os.getenv("RENDER_PRESET", "faster").strip()
TRANSITION = os.getenv("TRANSITION", "fade").strip().lower()
TARGET_LUFS = os.getenv("TARGET_LUFS", "-14").strip()
CHANNEL_NAME = os.getenv("CHANNEL_NAME", "Tech Byte Daily").strip()
YT_PRIVACY = os.getenv("YT_PRIVACY", "private").strip()
FONT_PATH = os.getenv("FONT_PATH", "").strip()

NUM_SHORTS = 3
LONG_STORIES = 5

# --- Studio (web app) ---------------------------------------------------------

DATA = BASE / "data"
PROJECTS = DATA / "projects"
MEDIA = DATA / "media"
STUDIO_CACHE = DATA / "cache"
for _path in (DATA, PROJECTS, MEDIA, STUDIO_CACHE):
    _path.mkdir(parents=True, exist_ok=True)

STUDIO_WIDTH = 1080
STUDIO_HEIGHT = 1920
STUDIO_FPS = int(os.getenv("STUDIO_FPS", str(RENDER_FPS)))
STUDIO_CRF = os.getenv("STUDIO_CRF", "19")
STUDIO_PRESET = os.getenv("STUDIO_PRESET", "medium").strip()
STUDIO_TRANSITION = os.getenv("STUDIO_TRANSITION", "fade").strip().lower()
STUDIO_INTRO = os.getenv("STUDIO_INTRO", "1").strip().lower() not in {"0", "false", "no"}
STUDIO_OUTRO = os.getenv("STUDIO_OUTRO", "1").strip().lower() not in {"0", "false", "no"}
VISUAL_MIN_SCORE = int(os.getenv("VISUAL_MIN_SCORE", "45"))
VISUAL_MAX_ALTERNATIVES = int(os.getenv("VISUAL_MAX_ALTERNATIVES", "8"))
VISUAL_CACHE_HOURS = int(os.getenv("VISUAL_CACHE_HOURS", "24"))
VISUAL_RERANK = os.getenv("VISUAL_RERANK", "1").strip().lower() not in {"0", "false", "no"}
STUDIO_AUTO_APPROVE = os.getenv("STUDIO_AUTO_APPROVE", "0").strip().lower() in {"1", "true", "yes"}
REMOTION_ENABLED = os.getenv("REMOTION_ENABLED", "0").strip().lower() in {"1", "true", "yes"}
REMOTION_DIR = BASE / "remotion"
STUDIO_SETTINGS = DATA / "settings.json"
STUDIO_MEDIA_INDEX = MEDIA / "index.json"
STUDIO_FONTS = BASE / "assets" / "fonts"
STUDIO_ASSETS = BASE / "assets"

FEEDS = {
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "TechCrunch": "https://techcrunch.com/feed/",
    "Gadgets 360": "https://www.gadgets360.com/rss/news",
    "Engadget": "https://www.engadget.com/rss.xml",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
}
