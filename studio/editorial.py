"""Editorial intelligence: research, structured scripts, fact audit, scene repair."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus, urlparse

import feedparser
import requests

import config
from studio import gemini, store
from studio.util import now_iso, tokenize, unique, word_count

VISUAL_TYPES = {
    "stock_video",
    "photograph",
    "chart",
    "map",
    "illustration",
    "motion_graphic",
    "split_screen",
}
CAMERA_MOTIONS = {
    "slow_push",
    "slow_pull",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "static",
}
TRANSITIONS = {"fade", "slide", "none"}
CONFIDENCE = {"confirmed", "reported", "unconfirmed"}
ENTITY_TYPES = {"person", "company", "product", "location", "event", "technology", "organization"}

RESEARCH_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "angle": {"type": "STRING"},
        "audience": {"type": "STRING"},
        "key_facts": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "fact": {"type": "STRING"},
                    "source_ref": {"type": "STRING"},
                    "confidence": {"type": "STRING", "enum": sorted(CONFIDENCE)},
                },
                "required": ["fact", "source_ref", "confidence"],
            },
        },
        "entities": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "type": {"type": "STRING", "enum": sorted(ENTITY_TYPES)},
                    "context": {"type": "STRING"},
                },
                "required": ["name", "type", "context"],
            },
        },
        "visual_constraints": {"type": "ARRAY", "items": {"type": "STRING"}},
        "do_not_depict": {"type": "ARRAY", "items": {"type": "STRING"}},
        "unknowns": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "summary", "angle", "audience", "key_facts", "entities",
        "visual_constraints", "do_not_depict", "unknowns",
    ],
}

SCENE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "scene_id": {"type": "STRING"},
        "narration": {"type": "STRING"},
        "visual_description": {"type": "STRING"},
        "primary_search_query": {"type": "STRING"},
        "alternative_search_queries": {
            "type": "ARRAY",
            "minItems": 2,
            "maxItems": 3,
            "items": {"type": "STRING"},
        },
        "visual_type": {"type": "STRING", "enum": sorted(VISUAL_TYPES)},
        "keywords": {"type": "ARRAY", "items": {"type": "STRING"}},
        "camera_motion": {"type": "STRING", "enum": sorted(CAMERA_MOTIONS)},
        "transition": {"type": "STRING", "enum": sorted(TRANSITIONS)},
        "caption": {"type": "STRING"},
        "emphasis_words": {"type": "ARRAY", "items": {"type": "STRING"}},
        "factual_visual_requirements": {"type": "STRING"},
        "source_refs": {"type": "ARRAY", "items": {"type": "STRING"}},
        "chart_data": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING"},
                    "value": {"type": "STRING"},
                },
                "required": ["label", "value"],
            },
        },
        "location": {"type": "STRING"},
    },
    "required": [
        "scene_id", "narration", "visual_description", "primary_search_query",
        "alternative_search_queries", "visual_type", "keywords", "camera_motion",
        "transition", "caption", "emphasis_words", "factual_visual_requirements",
        "source_refs",
    ],
}

SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "hook": {"type": "STRING"},
        "description": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "scenes": {"type": "ARRAY", "items": SCENE_SCHEMA},
    },
    "required": ["title", "hook", "description", "tags", "scenes"],
}

SCENE_NARRATION_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_id": {"type": "STRING"},
                    "narration": {"type": "STRING"},
                },
                "required": ["scene_id", "narration"],
            },
        },
    },
    "required": ["scenes"],
}

AUDIT_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "overall": {"type": "STRING", "enum": ["pass", "warn", "fail"]},
        "unsupported_claims": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_id": {"type": "STRING"},
                    "claim": {"type": "STRING"},
                    "reason": {"type": "STRING"},
                },
                "required": ["scene_id", "claim", "reason"],
            },
        },
        "risky_visuals": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_id": {"type": "STRING"},
                    "issue": {"type": "STRING"},
                },
                "required": ["scene_id", "issue"],
            },
        },
        "notes": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["overall", "unsupported_claims", "risky_visuals", "notes"],
}

FORMAT_RULES = {
    "reel": {
        "label": "vertical Instagram Reel",
        "scenes": "6 to 9",
        "words": "135 to 175",
        "duration": "45 to 60 seconds",
        "scene_words": "15 to 30",
    },
    "short": {
        "label": "YouTube Short",
        "scenes": "6 to 9",
        "words": "135 to 175",
        "duration": "45 to 60 seconds",
        "scene_words": "15 to 30",
    },
    "long": {
        "label": "long-form YouTube explainer",
        "scenes": "20 to 30",
        "words": "850 to 1200",
        "duration": "5 to 7 minutes",
        "scene_words": "26 to 40",
    },
}


# --- Source gathering ---------------------------------------------------------


def _clean_html(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _fetch_url(url: str) -> dict[str, Any] | None:
    try:
        response = requests.get(
            url,
            timeout=14,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"
                )
            },
        )
        response.raise_for_status()
        body = response.text
    except requests.RequestException:
        return None
    title_match = re.search(r"<title[^>]*>(.*?)</title>", body, flags=re.S | re.I)
    title = _clean_html(title_match.group(1)) if title_match else url
    content = _clean_html(body)
    # Prefer the readable middle of the page; keep the prompt bounded.
    content = content[:9000]
    publisher = urlparse(url).netloc.replace("www.", "")
    return {
        "title": title[:180],
        "url": url,
        "publisher": publisher,
        "content": content,
        "published": "",
    }


def _google_news(topic: str, limit: int = 6) -> list[dict[str, Any]]:
    url = (
        "https://news.google.com/rss/search?q="
        f"{quote_plus(topic)}&hl=en-US&gl=US&ceid=US:en"
    )
    try:
        response = requests.get(
            url,
            timeout=14,
            headers={"User-Agent": "SiliconSutra/1.0 (+research)"},
        )
        response.raise_for_status()
        feed = feedparser.parse(response.content)
    except Exception:
        return []
    items: list[dict[str, Any]] = []
    for entry in feed.entries[:limit]:
        title = _clean_html(entry.get("title", ""))
        link = entry.get("link") or ""
        if not title or not link:
            continue
        publisher = ""
        source = entry.get("source")
        if isinstance(source, dict):
            publisher = _clean_html(source.get("title", ""))
        items.append(
            {
                "title": title[:180],
                "url": link,
                "publisher": publisher or "Google News",
                "content": _clean_html(entry.get("summary", ""))[:1200],
                "published": str(entry.get("published", "")),
            }
        )
    return items


def _feed_matches(topic: str, limit: int = 5) -> list[dict[str, Any]]:
    tokens = tokenize(topic)
    if not tokens:
        return []
    items: list[dict[str, Any]] = []
    for source, feed_url in config.FEEDS.items():
        try:
            response = requests.get(
                feed_url,
                timeout=12,
                headers={"User-Agent": "SiliconSutra/1.0 (+research)"},
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)
        except Exception:
            continue
        for entry in feed.entries[:25]:
            title = _clean_html(entry.get("title", ""))
            summary = _clean_html(entry.get("summary", ""))
            link = entry.get("link") or ""
            if not title or not link:
                continue
            overlap = len(tokens & tokenize(title + " " + summary))
            if overlap == 0:
                continue
            items.append(
                {
                    "title": title[:180],
                    "url": link,
                    "publisher": source,
                    "content": summary[:1600],
                    "published": str(entry.get("published", "")),
                    "_overlap": overlap,
                }
            )
    items.sort(key=lambda item: item.get("_overlap", 0), reverse=True)
    for item in items:
        item.pop("_overlap", None)
    return items[:limit]


def gather_sources(topic: str, urls: list[str] | None = None) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(item: dict[str, Any] | None) -> None:
        if not item:
            return
        url = item.get("url") or ""
        if not url or url in seen:
            return
        seen.add(url)
        sources.append(item)

    for url in urls or []:
        if not re.match(r"^https?://", url):
            continue
        fetched = _fetch_url(url)
        if fetched:
            add(fetched)
        else:
            add(
                {
                    "title": urlparse(url).netloc,
                    "url": url,
                    "publisher": urlparse(url).netloc,
                    "content": "",
                    "published": "",
                }
            )
    for item in _feed_matches(topic):
        add(item)
    for item in _google_news(topic):
        add(item)
    for index, item in enumerate(sources, 1):
        item["id"] = f"S{index}"
    return sources[:10]


def _sources_block(sources: list[dict[str, Any]]) -> str:
    if not sources:
        return "NO SOURCES SUPPLIED."
    blocks = []
    for source in sources:
        blocks.append(
            f"[{source['id']}] {source.get('publisher') or 'Unknown'} — "
            f"{source.get('title')}\nURL: {source.get('url')}\n"
            f"{source.get('content') or source.get('title')}"
        )
    return "\n\n".join(blocks)


# --- Research -----------------------------------------------------------------


def research_topic(project: dict[str, Any], force: bool = False) -> dict[str, Any]:
    project_id = project["id"]
    if project.get("research") and not force:
        return project["research"]
    store.set_stage(project_id, "research", 5, "Gathering sources")
    store.log(project_id, "research", f"Researching: {project['topic']}")
    sources = gather_sources(project["topic"], project.get("sources_input"))
    store.log(
        project_id,
        "research",
        f"Collected {len(sources)} source(s)",
        data={"sources": [s["url"] for s in sources]},
    )
    store.set_stage(project_id, "research", 25, "Building factual brief")
    prompt = f"""You are the research desk for "{config.CHANNEL_NAME}", a technology news channel.
Build a strict factual brief for the topic below using ONLY the supplied source material.

TOPIC: {project['topic']}
FORMAT: {FORMAT_RULES.get(project.get('format'), FORMAT_RULES['reel'])['label']}
TONE: {project.get('tone', 'authoritative')}

SOURCE MATERIAL
{_sources_block(sources)}

RULES
- Use only facts explicitly present in the source material. Do not use outside knowledge.
- Never invent numbers, dates, quotes, names, products, or causal claims.
- Mark each fact's confidence: "confirmed" when the source states it as fact,
  "reported" when attributed to a report/whistleblower/rumour, "unconfirmed" otherwise.
- source_ref must be one supplied source id such as "S1". If a fact cannot be tied
  to a supplied source, omit it.
- entities: actual people, companies, products, locations, events, technologies.
- visual_constraints: what the video must avoid showing (for example a fabricated
  likeness of a named person, a fake event photo, or an invented product render).
- do_not_depict: real people or events that must not be depicted with generated imagery.
- unknowns: important unanswered questions. Say what is unclear instead of filling gaps.
- If the source material is thin, keep the brief short and honest; do not pad it.
- Return JSON only.

JSON shape:
{{"summary":"...","angle":"...","audience":"...",
"key_facts":[{{"fact":"...","source_ref":"S1","confidence":"reported"}}],
"entities":[{{"name":"...","type":"company","context":"..."}}],
"visual_constraints":["..."],"do_not_depict":["..."],"unknowns":["..."]}}
"""
    brief = gemini.generate_json(
        prompt,
        RESEARCH_SCHEMA,
        temperature=0.25,
        retries=3,
        cache_scope="research",
        project_id=project_id,
    )
    brief = _normalise_research(brief, sources)
    research = {
        **brief,
        "sources": [
            {
                "id": source["id"],
                "title": source.get("title"),
                "url": source.get("url"),
                "publisher": source.get("publisher"),
                "published": source.get("published"),
            }
            for source in sources
        ],
        "quality": "good" if len(sources) >= 2 else ("thin" if sources else "none"),
        "researched_at": now_iso(),
    }
    store.update_project(
        project_id,
        lambda item: item.update({"research": research, "status": "researched"}),
    )
    store.set_stage(project_id, "research", 100, "Research ready", status="researched")
    store.log(project_id, "research", f"Brief ready with {len(research['key_facts'])} facts")
    return research


def _normalise_research(brief: dict[str, Any], sources: list[dict[str, Any]]) -> dict[str, Any]:
    valid_ids = {source["id"] for source in sources}
    facts = []
    for fact in brief.get("key_facts") or []:
        if not isinstance(fact, dict) or not str(fact.get("fact") or "").strip():
            continue
        ref = str(fact.get("source_ref") or "")
        confidence = str(fact.get("confidence") or "unconfirmed")
        if confidence not in CONFIDENCE:
            confidence = "unconfirmed"
        facts.append(
            {
                "fact": str(fact["fact"]).strip(),
                "source_ref": ref if ref in valid_ids else (next(iter(valid_ids), "")),
                "confidence": confidence if ref in valid_ids else "unconfirmed",
            }
        )
    entities = []
    for entity in brief.get("entities") or []:
        if not isinstance(entity, dict) or not str(entity.get("name") or "").strip():
            continue
        kind = str(entity.get("type") or "technology")
        entities.append(
            {
                "name": str(entity["name"]).strip(),
                "type": kind if kind in ENTITY_TYPES else "technology",
                "context": str(entity.get("context") or "").strip(),
            }
        )
    return {
        "summary": str(brief.get("summary") or "").strip(),
        "angle": str(brief.get("angle") or "").strip(),
        "audience": str(brief.get("audience") or "Indian tech enthusiasts").strip(),
        "key_facts": facts[:10],
        "entities": entities[:14],
        "visual_constraints": [str(item).strip() for item in (brief.get("visual_constraints") or []) if str(item).strip()][:8],
        "do_not_depict": [str(item).strip() for item in (brief.get("do_not_depict") or []) if str(item).strip()][:8],
        "unknowns": [str(item).strip() for item in (brief.get("unknowns") or []) if str(item).strip()][:8],
    }


# --- Script -------------------------------------------------------------------


def _script_prompt(project: dict[str, Any], research: dict[str, Any], instructions: str = "") -> str:
    rules = FORMAT_RULES.get(project.get("format"), FORMAT_RULES["reel"])
    facts = "\n".join(
        f"- [{fact['source_ref']}/{fact['confidence']}] {fact['fact']}"
        for fact in research.get("key_facts") or []
    ) or "- No specific facts available; keep claims general and clearly contextual."
    entities = "\n".join(
        f"- {entity['name']} ({entity['type']}): {entity.get('context', '')}"
        for entity in research.get("entities") or []
    ) or "- None confirmed"
    constraints = "\n".join(f"- {item}" for item in research.get("visual_constraints") or [])
    avoid = "\n".join(f"- {item}" for item in research.get("do_not_depict") or [])
    unknowns = "\n".join(f"- {item}" for item in research.get("unknowns") or [])
    return f"""You are the head writer and visual director for "{config.CHANNEL_NAME}",
a premium technology news studio. Write an original {rules['label']} script and a
scene-by-scene visual plan.

TOPIC: {project['topic']}
TONE: {project.get('tone', 'authoritative')}
TARGET: {project.get('target_duration', 55)} seconds, {rules['scenes']} scenes,
{rules['words']} spoken words, {rules['scene_words']} words per scene.
EXTRA INSTRUCTIONS: {instructions or project.get('instructions') or 'None'}

FACTUAL BRIEF
Summary: {research.get('summary')}
Angle: {research.get('angle')}
Audience: {research.get('audience')}

FACTS (only these may be asserted):
{facts}

ENTITIES:
{entities}

VISUAL CONSTRAINTS:
{constraints or '- Use generic contextual footage; never fabricate a real event.'}

DO NOT DEPICT:
{avoid or '- Do not generate a real person’s likeness or a fake news photograph.'}

UNKNOWNS:
{unknowns or '- None listed'}

WRITING RULES
- Open with a concrete curiosity gap in the first 12-20 words. No greeting, no
  "in today's video", no generic hype.
- One idea per scene. Short spoken sentences. Contractions. Natural rhythm.
- Explain what changed, why it matters, who is affected, and what is still unclear.
- Every factual claim must come from the FACTS above. Never invent a number,
  date, quote, product feature, or source. If a detail is unclear, say so.
- Label rumours and leaks with "reportedly" or "rumoured".
- Pay off the hook before the final scene. End with a specific takeaway or a
  natural question, not "follow for more".
- Do not copy source sentences. Write original phrasing.

VISUAL DIRECTION RULES
- visual_description: what the camera literally sees. Include subject, action,
  setting, shot size and light. No abstract concepts.
- primary_search_query: 2-5 plain words a stock library would tag. Describe the
  picture, not the topic. No person names. Brand/product names only when the
  exact product is genuinely the subject and real footage may exist.
- alternative_search_queries: 2-3 genuinely different fallback shots, not
  synonyms of the primary query.
- visual_type: choose deliberately:
  stock_video = real motion B-roll; photograph = real still photo;
  chart = only when source-backed numbers exist; map = real location context;
  illustration = conceptual original graphic; motion_graphic = abstract/data
  graphic; split_screen = two complementary shots compared.
- Never request a fabricated photo of a real event or a generated likeness of a
  real person. For a named person, use contextual footage, a real supplied
  photo, or a motion graphic. Put that restriction in factual_visual_requirements.
- caption: a punchy on-screen headline, at most 40 characters, not a duplicate
  of the narration. Mobile-safe. Title case or sentence case.
- emphasis_words: 1-3 exact words that appear in the narration and deserve
  spoken/on-screen emphasis.
- keywords: 2-5 concrete nouns for graphics and accessibility.
- camera_motion: slow_push, slow_pull, pan_left, pan_right, tilt_up, tilt_down,
  or static. Vary it; do not use the same motion every scene.
- transition: almost always "fade"; use "slide" sparingly; "none" for a hard cut.
- source_refs: the source ids supporting this scene.
- chart_data: only for chart scenes and only values explicitly in the facts;
  otherwise omit or return [].
- location: only for map scenes and only a real place named in the sources.
- Vary the visual subjects across scenes. Do not repeat the same shot idea.
- Return JSON only.

JSON shape:
{{"title":"...","hook":"...","description":"2-3 sentences","tags":["..."],
"scenes":[{{"scene_id":"s1","narration":"...","visual_description":"...",
"primary_search_query":"...","alternative_search_queries":["...","..."],
"visual_type":"stock_video","keywords":["..."],"camera_motion":"slow_push",
"transition":"fade","caption":"...","emphasis_words":["..."],
"factual_visual_requirements":"...","source_refs":["S1"],
"chart_data":[],"location":null}}]}}
"""


def _expand_short_script(
    result: dict[str, Any],
    research: dict[str, Any],
    fmt: str,
    project_id: str,
) -> dict[str, Any]:
    raw_scenes = result.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError("cannot expand a script without scenes")
    minimum = 700 if fmt == "long" else 115
    total_words = sum(
        word_count(str(scene.get("narration") or ""))
        for scene in raw_scenes
        if isinstance(scene, dict)
    )
    if total_words >= minimum:
        return result

    target_words = 950 if fmt == "long" else 145
    per_scene = max(6, (target_words + len(raw_scenes) - 1) // len(raw_scenes))
    scenes = [
        {
            "scene_id": str(scene.get("scene_id") or f"s{index + 1}"),
            "narration": str(scene.get("narration") or "").strip(),
        }
        for index, scene in enumerate(raw_scenes)
        if isinstance(scene, dict)
    ]
    facts = "\n".join(
        f"- [{fact.get('source_ref', '')}/{fact.get('confidence', '')}] {fact.get('fact', '')}"
        for fact in research.get("key_facts") or []
        if isinstance(fact, dict) and fact.get("fact")
    ) or "- No specific facts available; do not add factual claims."
    prompt = f"""Expand the narration in this complete scene list. The draft is {total_words}
spoken words; the minimum is {minimum}, and the target is about {target_words}.

FACTS THAT MAY BE ASSERTED:
{facts}

DRAFT SCENES:
{json.dumps(scenes, ensure_ascii=False)}

Keep the same scene ids, order, sequence, and core meaning. Preserve existing
supported claims; add only useful explanation supported by the factual brief.
Do not invent facts, dates, numbers, product features, or names. Avoid filler and
repetition. Aim for about {per_scene} spoken words in each scene, with natural,
concise sentences. Return every scene with its original id and expanded narration.
Return JSON only.
"""
    expanded = gemini.generate_json(
        prompt,
        SCENE_NARRATION_SCHEMA,
        temperature=0.35,
        retries=3,
        cache_scope="script-expand",
        project_id=project_id,
    )
    expanded_scenes = expanded.get("scenes")
    if not isinstance(expanded_scenes, list) or len(expanded_scenes) != len(raw_scenes):
        raise ValueError("script expansion must return every scene")
    expanded_by_id: dict[str, str] = {}
    for scene in expanded_scenes:
        if not isinstance(scene, dict):
            raise ValueError("script expansion returned a malformed scene")
        scene_id = str(scene.get("scene_id") or "")
        narration = re.sub(r"\s+", " ", str(scene.get("narration") or "")).strip()
        if not scene_id or not narration or scene_id in expanded_by_id:
            raise ValueError("script expansion returned a missing or duplicate scene")
        expanded_by_id[scene_id] = narration

    updated = dict(result)
    updated_scenes = []
    for index, scene in enumerate(raw_scenes):
        if not isinstance(scene, dict):
            raise ValueError(f"scene {index + 1} is not an object")
        scene_id = str(scene.get("scene_id") or f"s{index + 1}")
        if scene_id not in expanded_by_id:
            raise ValueError(f"script expansion omitted scene {scene_id}")
        updated_scene = dict(scene)
        updated_scene["narration"] = expanded_by_id[scene_id]
        updated_scenes.append(updated_scene)
    updated["scenes"] = updated_scenes
    return updated


def generate_script(project: dict[str, Any], instructions: str = "", force: bool = False) -> dict[str, Any]:
    project_id = project["id"]
    research = project.get("research")
    if not research:
        research = research_topic(project)
        project = store.load_project(project_id)
    if project.get("script") and project.get("scenes") and not force:
        return project["script"]
    store.set_stage(project_id, "script", 10, "Writing script and visual plan", status="scripting")
    prompt = _script_prompt(project, research, instructions)
    attempt_prompt = prompt
    last_error = ""
    result: dict[str, Any] | None = None
    fmt = project.get("format", "reel")
    target_words = "950-1100" if fmt == "long" else "145-165"
    for attempt in range(3):
        try:
            result = gemini.generate_json(
                attempt_prompt,
                SCRIPT_SCHEMA,
                temperature=0.75,
                retries=3,
                cache_scope="script",
                project_id=project_id,
            )
            scenes = validate_script(result, research, project.get("format", "reel"))
            result["scenes"] = scenes
            break
        except (ValueError, gemini.GeminiError) as exc:
            last_error = str(exc)
            store.log(project_id, "script", f"Script validation failed: {last_error}", "warn")
            if attempt == 2:
                try:
                    expanded_result = _expand_short_script(
                        result or {}, research, fmt, project_id
                    )
                    scenes = validate_script(expanded_result, research, fmt)
                except (ValueError, gemini.GeminiError) as expansion_error:
                    store.log(
                        project_id,
                        "script",
                        f"Script expansion failed: {expansion_error}",
                        "warn",
                    )
                    raise ValueError(
                        f"Script generation failed validation: {last_error}; "
                        f"narration expansion failed: {expansion_error}"
                    ) from expansion_error
                result = expanded_result
                result["scenes"] = scenes
                break
            attempt_prompt = (
                f"{prompt}\n\nCORRECTION: the previous response failed validation: "
                f"{last_error}. Rewrite the complete script. For a reliable pass, "
                f"target {target_words} spoken words (not including title, description, "
                "or tags), distributed evenly across the requested scenes. Verify the "
                "spoken-word count before returning and follow every field and visual "
                "rule. Return JSON only."
            )
    if not result:
        raise ValueError(last_error or "Script generation failed")
    scenes = result["scenes"]
    _apply_estimates(scenes)
    script = {
        "title": str(result.get("title") or project["topic"]).strip(),
        "hook": str(result.get("hook") or scenes[0]["narration"]).strip(),
        "description": str(result.get("description") or "").strip(),
        "tags": unique([str(tag).strip().lstrip("#") for tag in result.get("tags") or []])[:10],
        "generated_at": now_iso(),
    }
    def mutate(item: dict[str, Any]) -> None:
        item["script"] = script
        item["scenes"] = scenes
        item["audit"] = None
        item["status"] = "script_ready"
        item["timeline"] = None
        item["render"] = None
        item["qa"] = None
        item["approval"] = {"approved": False, "approved_at": None}
        item["error"] = None
    store.update_project(project_id, mutate)
    store.set_stage(project_id, "script", 100, "Script ready for review", status="script_ready")
    store.log(project_id, "script", f"Script ready: {script['title']} ({len(scenes)} scenes)")
    return script


def validate_script(
    result: dict[str, Any],
    research: dict[str, Any],
    fmt: str = "reel",
) -> list[dict[str, Any]]:
    raw_scenes = result.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ValueError("script must contain a non-empty scenes array")
    rules = FORMAT_RULES.get(fmt, FORMAT_RULES["reel"])
    if fmt == "long":
        if not 18 <= len(raw_scenes) <= 32:
            raise ValueError(f"expected 20-30 scenes, got {len(raw_scenes)}")
    elif not 5 <= len(raw_scenes) <= 10:
        raise ValueError(f"expected 6-9 scenes, got {len(raw_scenes)}")
    source_ids = {source["id"] for source in research.get("sources") or []}
    scenes: list[dict[str, Any]] = []
    total_words = 0
    for index, raw in enumerate(raw_scenes):
        scene = validate_scene(raw, research, index)
        scenes.append(scene)
        total_words += word_count(scene["narration"])
    low, high = (700, 1250) if fmt == "long" else (115, 195)
    if not low <= total_words <= high:
        raise ValueError(
            f"expected {low}-{high} spoken words, got {total_words}"
        )
    return scenes


def validate_scene(raw: dict[str, Any], research: dict[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"scene {index + 1} is not an object")
    narration = re.sub(r"\s+", " ", str(raw.get("narration") or "")).strip()
    if not narration:
        raise ValueError(f"scene {index + 1} has no narration")
    words = word_count(narration)
    if words < 6 or words > 60:
        raise ValueError(f"scene {index + 1} has {words} words; expected 6-60")
    query = str(raw.get("primary_search_query") or "").strip()
    if not query:
        raise ValueError(f"scene {index + 1} has no primary_search_query")
    alternatives = [
        str(item).strip()
        for item in (raw.get("alternative_search_queries") or [])
        if str(item).strip()
    ]
    if len(alternatives) < 2:
        raise ValueError(f"scene {index + 1} needs at least 2 alternative queries")
    visual_type = str(raw.get("visual_type") or "stock_video").strip()
    if visual_type not in VISUAL_TYPES:
        raise ValueError(f"scene {index + 1} has unsupported visual_type {visual_type!r}")
    motion = str(raw.get("camera_motion") or "slow_push").strip()
    if motion not in CAMERA_MOTIONS:
        motion = "slow_push"
    transition = str(raw.get("transition") or "fade").strip()
    if transition not in TRANSITIONS:
        transition = "fade"
    caption = re.sub(r"\s+", " ", str(raw.get("caption") or "")).strip()
    if not caption:
        caption = narration[:40].rsplit(" ", 1)[0]
    if len(caption) > 52:
        raise ValueError(f"scene {index + 1} caption is too long ({len(caption)} chars)")
    emphasis = []
    narration_words = {re.sub(r"[^a-z0-9]", "", w.lower()) for w in narration.split()}
    for word in raw.get("emphasis_words") or []:
        clean = re.sub(r"[^a-z0-9]", "", str(word).lower())
        if clean and clean in narration_words:
            emphasis.append(str(word).strip())
    keywords = [str(item).strip() for item in (raw.get("keywords") or []) if str(item).strip()][:6]
    requirements = str(raw.get("factual_visual_requirements") or "").strip()
    if not requirements:
        requirements = (
            "Use only genuine, contextual footage. Do not fabricate a real event, "
            "person, product or news photograph."
        )
    source_ids = {source["id"] for source in research.get("sources") or []}
    refs = [str(ref) for ref in (raw.get("source_refs") or []) if str(ref) in source_ids]
    chart_data = []
    if visual_type == "chart" and refs:
        for point in raw.get("chart_data") or []:
            if isinstance(point, dict) and str(point.get("label") or "").strip() and str(point.get("value") or "").strip():
                chart_data.append(
                    {
                        "label": str(point["label"]).strip()[:30],
                        "value": str(point["value"]).strip()[:18],
                    }
                )
        chart_data = chart_data[:5]
    location = str(raw.get("location") or "").strip()[:80]
    return {
        "scene_id": f"s{index + 1}",
        "index": index,
        "narration": narration,
        "start_time": 0.0,
        "end_time": 0.0,
        "visual_description": re.sub(r"\s+", " ", str(raw.get("visual_description") or "")).strip(),
        "primary_search_query": query[:100],
        "alternative_search_queries": alternatives[:4],
        "visual_type": visual_type,
        "keywords": keywords,
        "camera_motion": motion,
        "transition": transition,
        "caption": caption[:52],
        "emphasis_words": emphasis[:3],
        "factual_visual_requirements": requirements,
        "source_refs": refs,
        "chart_data": chart_data,
        "location": location,
        "visual": {"selected": None, "alternatives": [], "score": None, "search_status": "pending"},
        "voice": None,
        "render": None,
        "qa": {"status": "pending", "issues": []},
    }


def _apply_estimates(scenes: list[dict[str, Any]], words_per_second: float = 2.55) -> None:
    cursor = 0.0
    for scene in scenes:
        duration = max(1.8, word_count(scene["narration"]) / words_per_second + 0.35)
        scene["start_time"] = round(cursor, 3)
        scene["end_time"] = round(cursor + duration, 3)
        cursor += duration


def audit_script(project: dict[str, Any]) -> dict[str, Any]:
    project_id = project["id"]
    research = project.get("research") or {}
    scenes = project.get("scenes") or []
    if not scenes:
        raise ValueError("Generate a script before auditing it")
    store.set_stage(project_id, "audit", 20, "Fact-checking the script", status="auditing")
    facts = "\n".join(
        f"- [{fact['source_ref']}/{fact['confidence']}] {fact['fact']}"
        for fact in research.get("key_facts") or []
    )
    scene_text = "\n".join(
        f"{scene['scene_id']}: {scene['narration']}" for scene in scenes
    )
    prompt = f"""You are a strict broadcast fact-checker for "{config.CHANNEL_NAME}".
Check the script ONLY against the supplied factual brief. Do not use outside knowledge.

FACTS:
{facts}

SCRIPT:
{scene_text}

RULES
- Flag every unsupported number, date, name, quote, product feature, causal claim,
  or implied fact that is not explicitly in the brief.
- Do not flag general context, opinions, or clearly labelled uncertainty.
- Flag visual requests that would require a fabricated real-world photo, a generated
  likeness of a real person, or an invented product render.
- overall = "pass" if no material issues, "warn" for minor/uncertain items,
  "fail" if a claim is presented as fact but unsupported.
- Return JSON only.
"""
    result = gemini.generate_json(
        prompt,
        AUDIT_SCHEMA,
        temperature=0.1,
        retries=3,
        cache_scope="audit",
        project_id=project_id,
    )
    audit = {
        "overall": result.get("overall") if result.get("overall") in {"pass", "warn", "fail"} else "warn",
        "unsupported_claims": result.get("unsupported_claims") or [],
        "risky_visuals": result.get("risky_visuals") or [],
        "notes": result.get("notes") or [],
        "audited_at": now_iso(),
    }
    store.update_project(project_id, lambda item: item.update({"audit": audit}))
    store.set_stage(project_id, "audit", 100, f"Fact audit: {audit['overall']}", status="script_ready")
    store.log(project_id, "audit", f"Fact audit finished: {audit['overall']}")
    return audit


def regenerate_scene(project: dict[str, Any], scene_id: str, instructions: str = "") -> dict[str, Any]:
    project_id = project["id"]
    scenes = project.get("scenes") or []
    target = next((scene for scene in scenes if scene.get("scene_id") == scene_id), None)
    if target is None:
        raise ValueError(f"Scene not found: {scene_id}")
    research = project.get("research") or {}
    store.set_stage(project_id, "script", 20, f"Rewriting {scene_id}", status="scripting")
    context = "\n".join(
        f"{scene['scene_id']}: {scene['narration']}" for scene in scenes
    )
    prompt = f"""You are the head writer and visual director for "{config.CHANNEL_NAME}".
Rewrite ONE scene of this technology news script.

TOPIC: {project['topic']}
FULL SCRIPT CONTEXT:
{context}

SCENE TO REPLACE: {scene_id}
CURRENT NARRATION: {target['narration']}
CURRENT CAPTION: {target.get('caption')}
EXTRA INSTRUCTIONS: {instructions or 'Make the scene more specific, visual and engaging.'}

FACTUAL BRIEF:
{json.dumps(research, ensure_ascii=False)[:6000]}

Keep the same story beat and factual constraints. Do not invent facts. Return one
scene object in exactly the same JSON shape, with a fresh visual plan. For a named
person, do not request a likeness. Return JSON only.
"""
    raw = gemini.generate_json(
        prompt,
        SCENE_SCHEMA,
        temperature=0.8,
        retries=3,
        cache_scope="scene",
        project_id=project_id,
    )
    scene = validate_scene(raw, research, target["index"])
    scene["scene_id"] = scene_id
    def mutate(item: dict[str, Any]) -> None:
        for index, existing in enumerate(item.get("scenes") or []):
            if existing.get("scene_id") == scene_id:
                item["scenes"][index] = scene
                break
        _apply_estimates(item["scenes"])
        item["status"] = "script_ready"
        item["audit"] = None
        item["timeline"] = None
        item["render"] = None
        item["qa"] = None
    store.update_project(project_id, mutate)
    store.set_stage(project_id, "script", 100, f"{scene_id} rewritten", status="script_ready")
    store.log(project_id, "script", f"Regenerated scene {scene_id}")
    return scene


def update_scene_fields(project: dict[str, Any], scene_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "narration", "visual_description", "primary_search_query",
        "alternative_search_queries", "visual_type", "keywords", "camera_motion",
        "transition", "caption", "emphasis_words", "factual_visual_requirements",
        "source_refs", "chart_data", "location",
    }
    scenes = project.get("scenes") or []
    target = next((scene for scene in scenes if scene.get("scene_id") == scene_id), None)
    if target is None:
        raise ValueError(f"Scene not found: {scene_id}")
    merged = {**target, **{key: value for key, value in patch.items() if key in allowed}}
    scene = validate_scene(merged, project.get("research") or {}, target["index"])
    scene["scene_id"] = scene_id
    scene["visual"] = target.get("visual") or scene["visual"]
    if "narration" in patch and patch["narration"] != target.get("narration"):
        scene["voice"] = None
        scene["render"] = None
        scene["qa"] = {"status": "pending", "issues": []}
    def mutate(item: dict[str, Any]) -> None:
        for index, existing in enumerate(item.get("scenes") or []):
            if existing.get("scene_id") == scene_id:
                item["scenes"][index] = scene
                break
        _apply_estimates(item["scenes"])
        item["timeline"] = None
        item["render"] = None
        item["qa"] = None
    store.update_project(project["id"], mutate)
    store.log(project["id"], "script", f"Updated scene {scene_id}")
    return scene


def project_summary(project: dict[str, Any]) -> dict[str, Any]:
    scenes = project.get("scenes") or []
    return {
        "scenes": len(scenes),
        "words": sum(word_count(scene.get("narration", "")) for scene in scenes),
        "estimated_duration": round(
            sum(
                max(1.8, word_count(scene.get("narration", "")) / 2.55 + 0.35)
                for scene in scenes
            ),
            1,
        ),
        "research_quality": (project.get("research") or {}).get("quality"),
        "audit": (project.get("audit") or {}).get("overall"),
    }
