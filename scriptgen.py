import json
import time
from typing import Any, Optional

import requests

from config import (
    CHANNEL_NAME,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LONG_STORIES,
    NUM_SHORTS,
)

CHAPTERS = {
    "HOOK",
    "WHAT CHANGED",
    "CONTEXT",
    "WHY IT MATTERS",
    "THE CATCH",
    "TAKEAWAY",
}

SCENE_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "narration": {"type": "STRING"},
        "keyword": {"type": "STRING"},
        "headline": {"type": "STRING"},
        "context": {"type": "STRING"},
        "chapter": {"type": "STRING", "enum": sorted(CHAPTERS)},
        "callout": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "value": {"type": "STRING"},
                "label": {"type": "STRING"},
            },
            "required": ["value", "label"],
        },
        "source_index": {"type": "INTEGER", "nullable": True},
    },
    "required": [
        "narration",
        "keyword",
        "headline",
        "context",
        "chapter",
        "callout",
        "source_index",
    ],
}

SHORTS_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "shorts": {
            "type": "ARRAY",
            "minItems": NUM_SHORTS,
            "maxItems": NUM_SHORTS,
            "items": {
                "type": "OBJECT",
                "properties": {
                    "source_index": {"type": "INTEGER"},
                    "title": {"type": "STRING"},
                    "scenes": {
                        "type": "ARRAY",
                        "items": SCENE_RESPONSE_SCHEMA,
                    },
                },
                "required": ["source_index", "title", "scenes"],
            },
        }
    },
    "required": ["shorts"],
}

LONG_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "source_indices": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "scenes": {"type": "ARRAY", "items": SCENE_RESPONSE_SCHEMA},
    },
    "required": ["title", "source_indices", "scenes"],
}

RULES = """
GENERAL RULES
- Audience: Indian tech enthusiasts. English, simple conversational words, energetic but not hype-y.
- Write for the ear: short sentences, contractions, natural rhythm, and clear spoken emphasis.
- Explain developments in original language; never copy or closely paraphrase source sentences.
- Separate reported facts from explanation and opinion. Facts must be supported by the supplied stories.
- Add useful background only when it is reliable and clearly framed as context, not as a new claim.
- Explain the practical consequence: who is affected, what changes, and why viewers should care.
- If an important detail is not in the source, say it is unclear instead of filling the gap.
- If it is a rumour/leak, say "reportedly" or "rumoured"; do not present it as confirmed.
- No politics, no stock/investment advice, no medical claims.
- "keyword" = 2-3 literal, filmable stock-video keywords describing a real physical scene a camera can shoot
  (examples: "laptop typing desk", "smartphone screen hands", "server rack lights", "developer coding monitor",
  "television living room", "microchip circuit board", "autonomous truck highway", "gaming controller hands").
  NEVER use brand names, people's names, abstract concepts ("question mark", "warning sign", "culture"),
  or off-topic metaphors ("shopping cart", "stage curtain", "store aisle", "empty stage").
- "headline" = a punchy, original on-screen phrase of 3-5 crisp words (short enough to read in 1 second).
- "context" = one crisp, viewer-friendly line of at most 14 words; complement the headline without repeating narration.
- "chapter" = one of "HOOK", "WHAT CHANGED", "CONTEXT", "WHY IT MATTERS", "THE CATCH", "TAKEAWAY".
- "callout" = null unless the source explicitly contains a useful number or short factual detail;
  otherwise {"value":"...","label":"..."}. Never invent or extrapolate a statistic. Keep value <= 30 chars and label <= 80 chars.
- "source_index" = the supplied story index supporting this scene, or null for a generic intro/outro.
- Design original editorial explainers: brisk scene changes, one idea per scene, purposeful visual keywords,
  a clear hook, evidence, context, consequence, limitations, and a concise takeaway.
- Return only valid JSON matching the requested schema.
""".strip()

STYLE = """
SPEAKING AND RETENTION STYLE
- Write like a sharp peer explaining a story, not a news anchor reading a press release.
- Shorts: the first 12-20 words must create a concrete curiosity gap. Use one idea per scene.
  Vary sentence length, use contractions, and avoid filler transitions ("essentially", "basically", "it is important to note").
- Include a small open loop and pay it off before the ending. The final scene should land the takeaway
  and ask a natural question or make a natural invitation, not a generic "follow for more".
- Long form: use a documentary cadence with clear signposting, short paragraphs, and periodic recaps.
  Keep the energy steady and let the stories breathe.
- Do not use fake urgency, fabricated numbers, or claims that the source does not support.
""".strip()


class _GeminiResponseFormatError(ValueError):
    def __init__(self, kind: str) -> None:
        self.kind = kind
        super().__init__(f"Gemini response must be a JSON object; received {kind}")


def _stories_text(stories: list[dict]) -> str:
    return "\n\n".join(
        f"[{index}] ({story['source']}) {story['title']}\n{story['summary']}"
        for index, story in enumerate(stories)
    )


def _response_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    result = json.loads(text)
    if not isinstance(result, dict):
        kind = "array" if isinstance(result, list) else type(result).__name__
        raise _GeminiResponseFormatError(kind)
    return result


def gemini_json(
    prompt: str,
    retries: int = 4,
    *,
    response_schema: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    if not GEMINI_API_KEY:
        raise RuntimeError("Set GEMINI_API_KEY in .env before generating scripts")
    if retries < 1:
        raise ValueError("retries must be at least 1")

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.8,
            "responseMimeType": "application/json",
            "responseSchema": response_schema or {"type": "OBJECT"},
        },
    }
    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    last_error = "No response received"
    retry_prompt = prompt
    for attempt in range(retries):
        try:
            request_body = {
                **body,
                "contents": [{"parts": [{"text": retry_prompt}]}],
            }
            response = requests.post(
                url, headers=headers, json=request_body, timeout=180
            )
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                try:
                    error_body = response.json()
                    detail = error_body.get("error", {}).get("message")
                except (ValueError, AttributeError):
                    detail = None
                if detail:
                    raise requests.HTTPError(
                        f"{exc}: {detail}", response=response
                    ) from exc
                raise
            payload = response.json()
            text = payload["candidates"][0]["content"]["parts"][0]["text"]
            return _response_json(text)
        except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
            last_error = str(exc)
            print(f"  | Gemini attempt {attempt + 1} failed: {last_error}")
            if (
                isinstance(exc, requests.HTTPError)
                and exc.response is not None
                and 400 <= exc.response.status_code < 500
                and exc.response.status_code != 429
            ):
                break
            if attempt + 1 < retries:
                if isinstance(exc, _GeminiResponseFormatError):
                    retry_prompt = (
                        f"{prompt}\n\n"
                        "Correction: your previous response was valid JSON, but its "
                        f"top-level value was {exc.kind} "
                        "instead of an object. Return one JSON object matching the "
                        "schema above. Do not return an array, string, or null."
                    )
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Gemini failed after {attempt + 1} attempts: {last_error}")


def _validate_scenes(
    data: dict[str, Any], key: str, story_count: int
) -> list[dict[str, Any]]:
    scenes = data.get(key)
    if not isinstance(scenes, list) or not scenes:
        raise ValueError(f"Generated script must contain a non-empty '{key}' array")
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise ValueError(f"Scene {index + 1} must be an object")
        for field in ("narration", "keyword"):
            if not isinstance(scene.get(field), str) or not scene[field].strip():
                raise ValueError(f"Scene {index + 1} is missing '{field}'")
        for field in ("headline", "context", "chapter"):
            if not isinstance(scene.get(field), str) or not scene[field].strip():
                raise ValueError(f"Scene {index + 1} is missing '{field}'")
        if scene["chapter"] not in CHAPTERS:
            raise ValueError(f"Scene {index + 1} has an unsupported chapter")
        if "source_index" not in scene:
            raise ValueError(f"Scene {index + 1} is missing 'source_index'")
        source_index = scene.get("source_index")
        if source_index is not None and (
            not isinstance(source_index, int)
            or isinstance(source_index, bool)
            or not 0 <= source_index < story_count
        ):
            raise ValueError(f"Scene {index + 1} must reference a valid source_index or null")
        callout = scene.get("callout")
        if "callout" not in scene or (callout is not None and (
            not isinstance(callout, dict)
            or not isinstance(callout.get("value"), str)
            or not isinstance(callout.get("label"), str)
            or not callout["value"].strip()
            or not callout["label"].strip()
        )):
            raise ValueError(
                f"Scene {index + 1} callout must have a value and label, or be null"
            )
    return scenes


def _word_count(text: str) -> int:
    return len(str(text).split())


def _script_stats(scenes: list[dict]) -> tuple[int, int, int]:
    words = [_word_count(scene.get("narration", "")) for scene in scenes]
    return len(scenes), sum(words), max(words) if words else 0


def _check_lengths(
    shorts: list[dict], *, long_form: bool = False, strict: bool = False
) -> None:
    if not strict:
        return
    errors = []
    for index, item in enumerate(shorts, 1):
        scenes = item.get("scenes", [])
        scene_count, total_words, longest = _script_stats(scenes)
        if long_form:
            if not 22 <= scene_count <= 34:
                errors.append(
                    f"Long video {index}: expected 22-34 scenes, got {scene_count}"
                )
            if not 850 <= total_words <= 1200:
                errors.append(
                    f"Long video {index}: expected 850-1200 spoken words, got {total_words}"
                )
            if longest > 40:
                errors.append(
                    f"Long video {index}: a scene has {longest} words; keep it under 40"
                )
        else:
            if not 5 <= scene_count <= 10:
                errors.append(
                    f"Short {index}: expected 5-10 scenes, got {scene_count}"
                )
            if not 130 <= total_words <= 195:
                errors.append(
                    f"Short {index}: expected 130-195 spoken words, got {total_words}"
                )
            if longest > 34:
                errors.append(
                    f"Short {index}: a scene has {longest} words; keep it under 34"
                )
    if errors:
        raise ValueError("; ".join(errors))


def make_shorts(stories: list[dict], strict: bool = False) -> list[dict]:
    prompt = f"""You write scripts for "{CHANNEL_NAME}", a daily tech-news YouTube channel.
Today's stories:
{_stories_text(stories)}

{STYLE}

Pick exactly {NUM_SHORTS} most interesting, DIFFERENT stories and write one YouTube Short
(45-55 seconds) for each. Prefer substantive AI, software, hardware, security, or gadget stories over
gift guides, listicles, or celebrity/entertainment blurbs.
- Use 7-10 scenes per Short and target 150-170 spoken words per Short.
- Scene 1 is the hook: 20-25 words, a specific claim or question that creates an open loop.
- Scenes 2+ should usually be 18-24 words each. One idea per scene. Use a different visual keyword when the picture should change.
- Use this sequence: hook -> what changed -> concise background -> practical impact
  -> limitation/unknown -> payoff/takeaway -> a natural closing question.
- The final scene must pay off the hook's open loop. Do not use a generic sign-off.
- Avoid generic "you won't believe" hooks, greetings, empty hype, and repeated conclusions.
{RULES}
JSON schema:
{{"shorts":[{{"source_index":0,"title":"...","description":"2 sentences","tags":["tag1","tag2"],
"scenes":[{{"narration":"...","keyword":"...","headline":"...","context":"...",
"chapter":"HOOK","callout":null,"source_index":0}}, ...]}}]}}
"""
    attempt_prompt = prompt
    for attempt in range(5):
        try:
            response = gemini_json(
                attempt_prompt, response_schema=SHORTS_RESPONSE_SCHEMA
            )
            shorts = response.get("shorts")
            if not isinstance(shorts, list):
                raise ValueError("Gemini response must contain a 'shorts' JSON array")
            if len(shorts) < NUM_SHORTS:
                raise ValueError(
                    f"Gemini returned {len(shorts)} Shorts; expected at least {NUM_SHORTS}"
                )
            for short in shorts[:NUM_SHORTS]:
                if not isinstance(short, dict):
                    raise ValueError("Each Short must be a JSON object")
                if not isinstance(short.get("title"), str) or not short["title"].strip():
                    raise ValueError("Each Short must have a title")
                _validate_scenes(short, "scenes", len(stories))
                source_index = short.get("source_index")
                if (
                    not isinstance(source_index, int)
                    or isinstance(source_index, bool)
                    or not 0 <= source_index < len(stories)
                ):
                    raise ValueError("Each Short must reference a valid source_index")
            if len({short["source_index"] for short in shorts[:NUM_SHORTS]}) < NUM_SHORTS:
                raise ValueError("Shorts must cover different source stories")
            _check_lengths(shorts[:NUM_SHORTS], strict=strict)
        except ValueError as exc:
            if not strict or attempt == 4:
                raise
            print(
                f"  | Shorts validation failed; requesting a rewrite "
                f"({attempt + 2}/5): {exc}"
            )
            attempt_prompt = (
                f"{prompt}\n\n"
                "Correction: the previous response failed validation: "
                f"{exc}. Return a complete corrected response. Follow every "
                "required field and enum in the schema, use valid source indices, "
                "and make each Short contain 7-10 scenes and 130-195 spoken words "
                "(target 150-170). For every Short below 150 words, expand the "
                "narration with source-supported explanation until it reaches the "
                "target; keep each scene under 34 words. Shorten any over 195 words. "
                "Revise the previous draft below instead of starting over. Count "
                "narration words in all three Shorts before returning JSON.\n"
                f"Previous draft JSON:\n{json.dumps(response, ensure_ascii=False)}"
            )
            continue
        return shorts[:NUM_SHORTS]
    raise RuntimeError("Unable to generate Shorts that meet the length requirements")


def make_long(
    stories: list[dict], short_titles: list[str], strict: bool = False
) -> dict[str, Any]:
    prompt = f"""You write scripts for "{CHANNEL_NAME}", a daily tech-news YouTube channel.
Today's stories:
{_stories_text(stories)}

Already used for Shorts today (prefer OTHER stories if enough exist): {short_titles}

{STYLE}

Write today's daily roundup video (about 5-6 minutes) covering the {LONG_STORIES}
best stories.
- Write exactly 30 scenes and target 950-1050 spoken words total.
- Each scene narration should be 30-36 words, and no scene may exceed 40 words.
- Open with a specific, factual hook, then a short original channel intro.
- Give each story its own mini-explainer: what changed -> evidence -> background ->
  who is affected and why it matters -> what remains unknown.
- Use concise spoken transitions and finish with a useful synthesis, not a generic sign-off.
- Vary pacing and visual keywords. Keep one idea per scene.
- For each story scene, set source_index to the supporting story; only generic intro/outro
  scenes may use null. Do not invent source-backed metrics for graphics.
{RULES}
JSON schema:
{{"title":"...","description":"3 sentences","tags":["tag1"],"source_indices":[0,1],
"scenes":[{{"narration":"...","keyword":"...","headline":"...","context":"...",
"chapter":"WHY IT MATTERS","callout":null,"source_index":0}}, ...]}}
"""
    attempt_prompt = prompt
    for attempt in range(6):
        try:
            result = gemini_json(
                attempt_prompt, response_schema=LONG_RESPONSE_SCHEMA
            )
            if not isinstance(result.get("title"), str) or not result["title"].strip():
                raise ValueError("Long video must have a title")
            _validate_scenes(result, "scenes", len(stories))
            indices = result.get("source_indices")
            if not isinstance(indices, list) or not all(
                isinstance(index, int)
                and not isinstance(index, bool)
                and 0 <= index < len(stories)
                for index in indices
            ):
                raise ValueError("Long video must contain valid source_indices")
            if not indices:
                raise ValueError("Long video must reference at least one source story")
            if any(
                scene.get("callout") is not None
                and scene.get("source_index") is None
                for scene in result["scenes"]
            ):
                raise ValueError(
                    "Long-video callouts must reference a supporting source_index"
                )
            _check_lengths([result], long_form=True, strict=strict)
        except ValueError as exc:
            if not strict or attempt == 5:
                raise
            _, previous_word_count, _ = _script_stats(result["scenes"])
            print(
                f"  | Long-video validation failed; requesting a rewrite "
                f"({attempt + 2}/6): {exc}"
            )
            attempt_prompt = (
                f"{prompt}\n\n"
                "Correction: the previous response failed validation: "
                f"{exc}. The previous draft has {previous_word_count} spoken words; "
                f"add at least {max(0, 850 - previous_word_count)} words. Rewrite "
                "with exactly 30 scenes, 30-36 words per narration, 850-1200 words "
                "total (target 950-1050), and no scene over 40 words. Expand with "
                "useful, source-supported explanation; do not invent facts. Count "
                "the spoken words before returning the JSON. Revise the previous "
                "draft below instead of starting over.\n"
                f"Previous draft JSON:\n{json.dumps(result, ensure_ascii=False)}"
            )
            continue
        return result
    raise RuntimeError("Unable to generate a long video that meets the requirements")
