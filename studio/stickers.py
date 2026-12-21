"""Original, controlled sticker artwork and scene-level visual metadata."""

from __future__ import annotations

import math
from io import BytesIO
from dataclasses import dataclass
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFilter
from pydantic import BaseModel, Field, ValidationError

from studio import graphics
from studio.util import digest, tokenize

ANIMATION_TYPES = (
    "none",
    "fade_in",
    "scale_in",
    "pop_bounce",
    "slide_in",
    "float",
    "rotate",
    "pulse",
    "draw_on",
    "glow_emphasis",
    "connection",
    "fade_out",
)

SCREEN_POSITIONS = (
    "upper_left",
    "upper_center",
    "upper_right",
    "middle_left",
    "center",
    "middle_right",
    "lower_left",
    "lower_center",
    "lower_right",
)

VISUAL_PRIORITIES = ("low", "medium", "high")
SEQUENCE_ASSETS = {
    "ai_training": ("data_processing", "ai_chip", "neural_network"),
    "cloud_data_flow": ("cloud_computing", "server_rack", "database"),
    "cybersecurity": ("data_pipeline", "encryption", "security_shield"),
    "wireless_device": ("smartphone", "internet_connection", "smart_home"),
    "robotics_automation": ("humanoid_robot", "robotic_arm", "autonomous_vehicle"),
    "database_flow": ("database", "data_pipeline", "cloud_computing"),
    "growth_chart": ("data_processing", "stock_chart", "growth"),
}
SEQUENCE_TYPES = ("none", *SEQUENCE_ASSETS)


@dataclass(frozen=True)
class StickerAsset:
    sticker_id: str
    category: str
    label: str
    keywords: tuple[str, ...]
    glyph: str
    animation: str


def _asset(
    sticker_id: str,
    category: str,
    label: str,
    keywords: str,
    glyph: str,
    animation: str,
) -> StickerAsset:
    return StickerAsset(
        sticker_id=sticker_id,
        category=category,
        label=label,
        keywords=tuple(keywords.split()),
        glyph=glyph,
        animation=animation,
    )


_ASSETS = (
    _asset("ai_chip", "ai_ml", "AI chip", "ai artificial intelligence chip inference", "chip", "glow_emphasis"),
    _asset("neural_network", "ai_ml", "Neural network", "neural network nodes machine learning", "network", "connection"),
    _asset("ml_nodes", "ai_ml", "Machine-learning nodes", "machine learning model nodes training", "network", "connection"),
    _asset("chatbot", "ai_ml", "Chatbot", "chatbot assistant conversation language model", "bot", "pop_bounce"),
    _asset("robot_head", "ai_ml", "Robot head", "robot ai assistant artificial intelligence", "bot", "float"),
    _asset("data_processing", "ai_ml", "Data processing", "data processing compute pipeline", "pipeline", "connection"),
    _asset("model_training", "ai_ml", "Model training", "model training ai neural compute", "chip", "pulse"),
    _asset("gpu", "hardware", "GPU", "gpu graphics processor accelerator compute", "gpu", "glow_emphasis"),
    _asset("cpu", "hardware", "CPU", "cpu processor central processing unit", "chip", "pulse"),
    _asset("ram", "hardware", "RAM", "ram memory storage module", "ram", "pulse"),
    _asset("semiconductor", "hardware", "Semiconductor", "semiconductor wafer chip fabrication", "chip", "glow_emphasis"),
    _asset("motherboard", "hardware", "Motherboard", "motherboard circuit board components", "board", "draw_on"),
    _asset("computer_processor", "hardware", "Computer processor", "computer processor cpu silicon", "chip", "pulse"),
    _asset("graphics_card", "hardware", "Graphics card", "graphics card gpu gaming compute", "gpu", "glow_emphasis"),
    _asset("cloud_computing", "cloud_infrastructure", "Cloud computing", "cloud computing internet services", "cloud", "float"),
    _asset("server_rack", "cloud_infrastructure", "Server rack", "server rack data centre infrastructure", "server", "pulse"),
    _asset("database", "cloud_infrastructure", "Database", "database data storage records", "database", "connection"),
    _asset("data_centre", "cloud_infrastructure", "Data centre", "data centre servers infrastructure", "server", "pulse"),
    _asset("network_nodes", "cloud_infrastructure", "Network nodes", "network nodes internet connectivity", "network", "connection"),
    _asset("internet_connection", "cloud_infrastructure", "Internet connection", "internet connection wireless network", "network", "connection"),
    _asset("data_pipeline", "cloud_infrastructure", "Data pipeline", "data pipeline cloud flow", "pipeline", "connection"),
    _asset("security_shield", "cybersecurity", "Security shield", "security shield cyber protection", "shield", "glow_emphasis"),
    _asset("digital_lock", "cybersecurity", "Digital lock", "digital lock privacy secure", "lock", "scale_in"),
    _asset("firewall", "cybersecurity", "Firewall", "firewall network protection cyber", "shield", "pulse"),
    _asset("hacker_threat", "cybersecurity", "Threat alert", "cyber threat hacker phishing malware", "threat", "pulse"),
    _asset("encryption", "cybersecurity", "Encryption", "encryption key cryptography secure data", "lock", "draw_on"),
    _asset("authentication", "cybersecurity", "Authentication", "authentication identity biometrics secure", "fingerprint", "draw_on"),
    _asset("privacy_protection", "cybersecurity", "Privacy protection", "privacy protection personal data shield", "shield", "fade_in"),
    _asset("humanoid_robot", "robotics_automation", "Humanoid robot", "humanoid robot automation", "robot", "float"),
    _asset("robotic_arm", "robotics_automation", "Robotic arm", "robotic arm industrial automation", "arm", "rotate"),
    _asset("autonomous_vehicle", "robotics_automation", "Autonomous vehicle", "autonomous vehicle self driving car", "car", "slide_in"),
    _asset("industrial_automation", "robotics_automation", "Industrial automation", "industrial automation robot factory", "arm", "connection"),
    _asset("drone", "robotics_automation", "Drone", "drone autonomous flying sensors", "drone", "float"),
    _asset("sensors", "robotics_automation", "Sensors", "sensor lidar camera detection", "sensors", "pulse"),
    _asset("smartphone", "consumer_technology", "Smartphone", "smartphone mobile phone device", "phone", "slide_in"),
    _asset("laptop", "consumer_technology", "Laptop", "laptop computer notebook", "laptop", "scale_in"),
    _asset("smartwatch", "consumer_technology", "Smartwatch", "smartwatch wearable device", "watch", "pulse"),
    _asset("satellite", "consumer_technology", "Satellite", "satellite orbit communication space", "satellite", "rotate"),
    _asset("smart_home", "consumer_technology", "Smart home", "smart home connected devices", "home", "connection"),
    _asset("ar_vr_headset", "consumer_technology", "AR/VR headset", "ar vr headset virtual reality", "headset", "glow_emphasis"),
    _asset("startup", "business_finance", "Startup", "startup company launch founder", "rocket", "pop_bounce"),
    _asset("investment", "business_finance", "Investment", "investment capital funding finance", "coins", "scale_in"),
    _asset("stock_chart", "business_finance", "Stock chart", "stock chart shares market price", "chart", "draw_on"),
    _asset("revenue", "business_finance", "Revenue", "revenue earnings sales money", "coins", "pulse"),
    _asset("growth", "business_finance", "Growth", "growth increase trend progress", "chart", "draw_on"),
    _asset("competition", "business_finance", "Competition", "competition rivals market comparison", "versus", "slide_in"),
    _asset("company_acquisition", "business_finance", "Company acquisition", "company acquisition merger deal", "handshake", "scale_in"),
    _asset("mascot_idle", "mascot", "Robot mascot · idle", "silicon sutra mascot robot idle", "mascot_idle", "float"),
    _asset("mascot_explaining", "mascot", "Robot mascot · explaining", "silicon sutra mascot explaining robot", "mascot_explaining", "fade_in"),
    _asset("mascot_pointing_left", "mascot", "Robot mascot · pointing left", "silicon sutra mascot pointing left", "mascot_pointing_left", "slide_in"),
    _asset("mascot_pointing_right", "mascot", "Robot mascot · pointing right", "silicon sutra mascot pointing right", "mascot_pointing_right", "slide_in"),
    _asset("mascot_thinking", "mascot", "Robot mascot · thinking", "silicon sutra mascot thinking robot", "mascot_thinking", "float"),
    _asset("mascot_surprised", "mascot", "Robot mascot · surprised", "silicon sutra mascot surprised robot", "mascot_surprised", "pop_bounce"),
    _asset("mascot_celebrating", "mascot", "Robot mascot · celebrating", "silicon sutra mascot celebrating robot", "mascot_celebrating", "pop_bounce"),
    _asset("mascot_working_laptop", "mascot", "Robot mascot · working", "silicon sutra mascot working laptop", "mascot_working_laptop", "pulse"),
    _asset("mascot_presenting_stats", "mascot", "Robot mascot · statistics", "silicon sutra mascot presenting statistics", "mascot_presenting_stats", "draw_on"),
    _asset("mascot_holding_tech", "mascot", "Robot mascot · holding tech", "silicon sutra mascot holding technology", "mascot_holding_tech", "scale_in"),
)

STICKERS: dict[str, StickerAsset] = {asset.sticker_id: asset for asset in _ASSETS}
CATEGORIES = {
    "ai_ml": "AI & machine learning",
    "hardware": "Hardware",
    "cloud_infrastructure": "Cloud & infrastructure",
    "cybersecurity": "Cybersecurity",
    "robotics_automation": "Robotics & automation",
    "consumer_technology": "Consumer technology",
    "business_finance": "Business & finance",
    "mascot": "Silicon Sutra mascot",
    "none": "No sticker",
}

StickerId = Literal[
    "none",
    "ai_chip",
    "neural_network",
    "ml_nodes",
    "chatbot",
    "robot_head",
    "data_processing",
    "model_training",
    "gpu",
    "cpu",
    "ram",
    "semiconductor",
    "motherboard",
    "computer_processor",
    "graphics_card",
    "cloud_computing",
    "server_rack",
    "database",
    "data_centre",
    "network_nodes",
    "internet_connection",
    "data_pipeline",
    "security_shield",
    "digital_lock",
    "firewall",
    "hacker_threat",
    "encryption",
    "authentication",
    "privacy_protection",
    "humanoid_robot",
    "robotic_arm",
    "autonomous_vehicle",
    "industrial_automation",
    "drone",
    "sensors",
    "smartphone",
    "laptop",
    "smartwatch",
    "satellite",
    "smart_home",
    "ar_vr_headset",
    "startup",
    "investment",
    "stock_chart",
    "revenue",
    "growth",
    "competition",
    "company_acquisition",
    "mascot_idle",
    "mascot_explaining",
    "mascot_pointing_left",
    "mascot_pointing_right",
    "mascot_thinking",
    "mascot_surprised",
    "mascot_celebrating",
    "mascot_working_laptop",
    "mascot_presenting_stats",
    "mascot_holding_tech",
]


class VisualMetadata(BaseModel):
    scene_id: str = Field(min_length=1, max_length=40)
    narration: str = Field(min_length=1, max_length=2400)
    narration_start: float = Field(ge=0, le=3600)
    narration_end: float = Field(ge=0, le=3600)
    topic_keywords: list[str] = Field(default_factory=list)
    primary_concept: str = Field(default="", max_length=100)
    sticker_category: str = Field(default="none", max_length=40)
    sticker_id: StickerId = "none"
    animation_type: Literal[
        "none",
        "fade_in",
        "scale_in",
        "pop_bounce",
        "slide_in",
        "float",
        "rotate",
        "pulse",
        "draw_on",
        "glow_emphasis",
        "connection",
        "fade_out",
    ] = "none"
    animation_duration: float = Field(default=1.2, ge=0.1, le=6)
    entrance_time: float = Field(default=0, ge=0, le=3600)
    exit_time: float = Field(default=6, ge=0, le=3600)
    screen_position: Literal[
        "upper_left",
        "upper_center",
        "upper_right",
        "middle_left",
        "center",
        "middle_right",
        "lower_left",
        "lower_center",
        "lower_right",
    ] = "upper_right"
    visual_priority: Literal["low", "medium", "high"] = "medium"
    optional_label: str = Field(default="", max_length=40)
    explanatory_purpose: str = Field(default="", max_length=240)
    scale: float = Field(default=1.0, ge=0.55, le=1.25)
    sequence_id: Literal[
        "none",
        "ai_training",
        "cloud_data_flow",
        "cybersecurity",
        "wireless_device",
        "robotics_automation",
        "database_flow",
        "growth_chart",
    ] = "none"
    enabled: bool = True

    class Config:
        extra = "forbid"


def _terms(text: str) -> set[str]:
    return {word for word in tokenize(text) if len(word) > 2}


def select_fallback(
    scene: dict[str, Any],
    topic: str = "",
    exclude_ids: set[str] | None = None,
) -> StickerAsset | None:
    """Choose a controlled, relevant local asset without external generation."""
    context = " ".join(
        [
            topic,
            str(scene.get("narration") or ""),
            str(scene.get("caption") or ""),
            str(scene.get("visual_description") or ""),
            str(scene.get("primary_search_query") or ""),
            " ".join(str(item) for item in scene.get("keywords") or []),
        ]
    )
    context_terms = _terms(context)
    if not context_terms:
        return None
    best: tuple[int, StickerAsset] | None = None
    context_text = context.casefold()
    excluded = exclude_ids or set()
    for asset in _ASSETS:
        if asset.category == "mascot" or asset.sticker_id in excluded:
            continue
        score = len(context_terms & _terms(" ".join(asset.keywords)))
        phrase = asset.label.casefold()
        if phrase and phrase in context_text:
            score += 5
        if score >= 2 and (best is None or score > best[0]):
            best = (score, asset)
    return best[1] if best else None


def relevance_score(sticker_id: str, scene: dict[str, Any]) -> int:
    asset = STICKERS.get(sticker_id)
    if asset is None:
        return 0
    metadata = scene.get("visual_metadata") or {}
    context = " ".join(
        [
            str(scene.get("narration") or ""),
            str(scene.get("caption") or ""),
            str(scene.get("visual_description") or ""),
            str(scene.get("primary_search_query") or ""),
            str(metadata.get("primary_concept") or ""),
            str(metadata.get("explanatory_purpose") or ""),
            " ".join(str(item) for item in metadata.get("topic_keywords") or []),
        ]
    )
    score = len(_terms(context) & _terms(" ".join((*asset.keywords, asset.label))))
    if asset.label.casefold() in context.casefold():
        score += 5
    return score


def build_metadata(
    raw: dict[str, Any] | None,
    *,
    scene_id: str,
    narration: str,
    context: dict[str, Any] | None = None,
    topic: str = "",
    narration_start: float = 0.0,
    narration_end: float = 0.0,
) -> VisualMetadata:
    """Validate model/user metadata and replace invalid selections safely."""
    values = dict(raw) if isinstance(raw, dict) else {}
    values.update(
        {
            "scene_id": scene_id,
            "narration": narration,
            "narration_start": narration_start,
            "narration_end": narration_end,
        }
    )
    fallback = select_fallback(context or {"narration": narration}, topic)
    if "sticker_id" not in values and fallback is not None:
        values.update(
            {
                "sticker_category": fallback.category,
                "sticker_id": fallback.sticker_id,
                "animation_type": fallback.animation,
                "primary_concept": fallback.label,
                "topic_keywords": list(fallback.keywords[:5]),
                "explanatory_purpose": f"Illustrate {fallback.label.lower()} in this scene.",
            }
        )
    try:
        metadata = VisualMetadata(**values)
    except ValidationError:
        # Invalid optional model output must not invalidate an otherwise valid script.
        metadata = VisualMetadata(
            scene_id=scene_id,
            narration=narration,
            narration_start=narration_start,
            narration_end=narration_end,
            sticker_category=fallback.category if fallback else "none",
            sticker_id=fallback.sticker_id if fallback else "none",
            animation_type=fallback.animation if fallback else "none",
            primary_concept=fallback.label if fallback else "",
            topic_keywords=list(fallback.keywords[:5]) if fallback else [],
            explanatory_purpose=(
                f"Illustrate {fallback.label.lower()} in this scene." if fallback else ""
            ),
        )

    if metadata.sticker_id == "none":
        metadata.sticker_category = "none"
        metadata.animation_type = "none"
        return metadata

    asset = STICKERS.get(metadata.sticker_id)
    if asset is None:
        asset = select_fallback(context or {"narration": narration}, topic)
        if asset is None:
            metadata.sticker_id = "none"
            metadata.sticker_category = "none"
            metadata.animation_type = "none"
            return metadata
        metadata.sticker_id = asset.sticker_id
    metadata.sticker_category = asset.category
    if metadata.animation_type == "none":
        metadata.animation_type = asset.animation
    if not metadata.primary_concept:
        metadata.primary_concept = asset.label
    if not metadata.topic_keywords:
        metadata.topic_keywords = list(asset.keywords[:5])
    if not metadata.explanatory_purpose:
        metadata.explanatory_purpose = f"Illustrate {asset.label.lower()} in this scene."
    return metadata


def public_catalogue() -> dict[str, Any]:
    return {
        "categories": [{"id": key, "label": label} for key, label in CATEGORIES.items()],
        "animations": list(ANIMATION_TYPES),
        "sequences": [{"id": "none", "label": "Single sticker"}]
        + [
            {"id": key, "label": key.replace("_", " ").title()}
            for key in SEQUENCE_ASSETS
        ],
        "positions": list(SCREEN_POSITIONS),
        "stickers": [
            {
                "id": item.sticker_id,
                "category": item.category,
                "label": item.label,
                "keywords": list(item.keywords),
                "default_animation": item.animation,
                "preview_url": f"/api/stickers/{item.sticker_id}/preview",
            }
            for item in _ASSETS
        ],
    }


def _ease(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3 - 2 * value)


def _alpha(color: tuple[int, int, int], alpha: int) -> tuple[int, int, int, int]:
    return color[0], color[1], color[2], max(0, min(255, alpha))


def _draw_chip(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    side = 172 * s
    x0, y0 = x - side / 2, y - side / 2
    width = max(3, int(8 * s))
    draw.rounded_rectangle((x0, y0, x0 + side, y0 + side), radius=int(22 * s), fill=(242, 247, 255, 255), outline=_alpha(color, 255), width=width)
    inner = side * 0.55
    draw.rounded_rectangle((x - inner / 2, y - inner / 2, x + inner / 2, y + inner / 2), radius=int(12 * s), fill=_alpha(color, 255))
    for offset in (-0.31, 0, 0.31):
        for direction in (-1, 1):
            px = x + offset * side
            draw.line((px, y0 - 20 * s, px, y0 + (0 if direction < 0 else side) + 20 * s), fill=_alpha(color, 255), width=max(3, int(6 * s)))
            py = y + offset * side
            xx = x0 - 20 * s if direction < 0 else x0 + side + 20 * s
            draw.line((xx, py, xx + (0 if direction < 0 else 20 * s), py), fill=_alpha(color, 255), width=max(3, int(6 * s)))
    dot_r = 7 * s
    for index in range(3):
        if progress >= (index + 1) / 4:
            px = x - 25 * s + index * 25 * s
            draw.ellipse((px - dot_r, y - 25 * s - dot_r, px + dot_r, y - 25 * s + dot_r), fill=(255, 255, 255, 255))


def _draw_network(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    points = [
        (x - 90 * s, y - 52 * s),
        (x, y - 92 * s),
        (x + 88 * s, y - 46 * s),
        (x - 62 * s, y + 58 * s),
        (x + 60 * s, y + 68 * s),
        (x, y + 5 * s),
    ]
    edges = ((0, 1), (1, 2), (0, 5), (1, 5), (2, 5), (3, 5), (4, 5), (3, 4))
    width = max(3, int(6 * s))
    for index, (a, b) in enumerate(edges):
        if progress >= index / max(1, len(edges)):
            draw.line((*points[a], *points[b]), fill=_alpha(color, 220), width=width)
    radius = 15 * s
    for index, (px, py) in enumerate(points):
        if progress >= max(0.08, index / len(points)):
            fill = (255, 255, 255, 255) if index != 5 else _alpha(color, 255)
            draw.ellipse((px - radius, py - radius, px + radius, py + radius), fill=fill, outline=_alpha(color, 255), width=max(3, int(5 * s)))


def _draw_cloud(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int]) -> None:
    width = max(4, int(8 * s))
    draw.ellipse((x - 105 * s, y - 12 * s, x - 22 * s, y + 68 * s), fill=(247, 250, 255, 255), outline=_alpha(color, 255), width=width)
    draw.ellipse((x - 50 * s, y - 65 * s, x + 36 * s, y + 65 * s), fill=(247, 250, 255, 255), outline=_alpha(color, 255), width=width)
    draw.ellipse((x + 6 * s, y - 28 * s, x + 100 * s, y + 68 * s), fill=(247, 250, 255, 255), outline=_alpha(color, 255), width=width)
    draw.rounded_rectangle((x - 72 * s, y + 12 * s, x + 76 * s, y + 72 * s), radius=int(26 * s), fill=(247, 250, 255, 255), outline=_alpha(color, 255), width=width)


def _draw_server(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    width = max(3, int(7 * s))
    for row in range(3):
        top = y - 82 * s + row * 58 * s
        draw.rounded_rectangle((x - 82 * s, top, x + 82 * s, top + 44 * s), radius=int(9 * s), fill=(245, 248, 253, 255), outline=_alpha(color, 255), width=width)
        for led in range(2):
            r = 6 * s
            cx = x - 56 * s + led * 26 * s
            on = progress > (row + led) * 0.12
            draw.ellipse((cx - r, top + 16 * s - r, cx + r, top + 16 * s + r), fill=_alpha((40, 170, 140) if on else (190, 202, 220), 255))
        draw.line((x + 14 * s, top + 22 * s, x + 58 * s, top + 22 * s), fill=_alpha(color, 180), width=max(3, int(4 * s)))


def _draw_shield(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    points = [(x, y - 105 * s), (x + 82 * s, y - 72 * s), (x + 68 * s, y + 22 * s), (x, y + 104 * s), (x - 68 * s, y + 22 * s), (x - 82 * s, y - 72 * s)]
    draw.polygon(points, fill=(241, 247, 255, 255), outline=_alpha(color, 255))
    draw.line(points + [points[0]], fill=_alpha(color, 255), width=max(4, int(8 * s)), joint="curve")
    if progress > 0.42:
        draw.line((x - 34 * s, y + 1 * s, x - 6 * s, y + 30 * s, x + 45 * s, y - 34 * s), fill=_alpha((41, 154, 126), 255), width=max(5, int(11 * s)), joint="curve")


def _draw_phone(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    width = max(4, int(8 * s))
    draw.rounded_rectangle((x - 68 * s, y - 112 * s, x + 68 * s, y + 112 * s), radius=int(22 * s), fill=(248, 250, 254, 255), outline=_alpha(color, 255), width=width)
    draw.rounded_rectangle((x - 51 * s, y - 78 * s, x + 51 * s, y + 69 * s), radius=int(7 * s), fill=_alpha((222, 237, 255), 255), outline=_alpha(color, 180), width=max(2, int(3 * s)))
    draw.ellipse((x - 6 * s, y + 84 * s, x + 6 * s, y + 96 * s), fill=_alpha(color, 255))
    if progress > 0.25:
        for ring in range(1, 4):
            radius = (28 + ring * 13) * s
            draw.arc((x - radius, y - radius, x + radius, y + radius), 205, 335, fill=_alpha((41, 154, 126), 210), width=max(3, int(5 * s)))


def _draw_chart(draw: ImageDraw.ImageDraw, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    left, top = x - 106 * s, y + 82 * s
    points = [(x - 94 * s, y + 48 * s), (x - 48 * s, y + 18 * s), (x - 5 * s, y + 34 * s), (x + 32 * s, y - 22 * s), (x + 83 * s, y - 75 * s)]
    draw.line((left, y - 88 * s, left, top, x + 105 * s, top), fill=_alpha(color, 255), width=max(3, int(6 * s)))
    if progress > 0.1:
        segment_count = max(1, min(len(points) - 1, int(progress * (len(points) - 1))))
        visible = points[: segment_count + 1]
        if len(visible) > 1:
            draw.line(visible, fill=_alpha((35, 145, 130), 255), width=max(5, int(10 * s)), joint="curve")
        for px, py in visible:
            r = 7 * s
            draw.ellipse((px - r, py - r, px + r, py + r), fill=_alpha((35, 145, 130), 255))
    draw.polygon([(x + 83 * s, y - 75 * s), (x + 56 * s, y - 68 * s), (x + 78 * s, y - 50 * s)], fill=_alpha((35, 145, 130), 255))


def _draw_simple(draw: ImageDraw.ImageDraw, glyph: str, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    width = max(4, int(8 * s))
    pale = (246, 249, 253, 255)
    line = _alpha(color, 255)
    if glyph in {"chip", "gpu"}:
        _draw_chip(draw, x, y, s * (1.0 if glyph == "chip" else 1.12), color, progress)
        if glyph == "gpu":
            draw.rounded_rectangle((x - 108 * s, y - 46 * s, x + 108 * s, y + 46 * s), radius=int(12 * s), outline=line, width=width)
            draw.line((x - 132 * s, y - 32 * s, x - 108 * s, y - 32 * s), fill=line, width=width)
            draw.line((x - 132 * s, y + 32 * s, x - 108 * s, y + 32 * s), fill=line, width=width)
        return
    if glyph == "network":
        _draw_network(draw, x, y, s, color, progress)
        return
    if glyph == "cloud":
        _draw_cloud(draw, x, y, s, color)
        draw.line((x, y + 55 * s, x, y + 101 * s), fill=line, width=width)
        draw.polygon([(x - 15 * s, y + 90 * s), (x + 15 * s, y + 90 * s), (x, y + 110 * s)], fill=line)
        return
    if glyph == "server":
        _draw_server(draw, x, y, s, color, progress)
        return
    if glyph in {"shield", "threat"}:
        _draw_shield(draw, x, y, s, color, progress)
        if glyph == "threat":
            draw.polygon([(x + 100 * s, y - 95 * s), (x + 135 * s, y - 28 * s), (x + 65 * s, y - 28 * s)], fill=_alpha((226, 151, 63), 245))
            draw.line((x + 100 * s, y - 75 * s, x + 100 * s, y - 52 * s), fill=_alpha((255, 255, 255), 255), width=width)
        return
    if glyph == "phone":
        _draw_phone(draw, x, y, s, color, progress)
        return
    if glyph == "chart":
        _draw_chart(draw, x, y, s, color, progress)
        return
    if glyph == "bot":
        _draw_mascot(draw, "mascot_idle", x, y, s, color, progress)
        draw.rounded_rectangle((x + 76 * s, y - 94 * s, x + 144 * s, y - 38 * s), radius=int(14 * s), fill=pale, outline=line, width=width)
        draw.line((x + 91 * s, y - 75 * s, x + 130 * s, y - 75 * s), fill=line, width=max(2, int(4 * s)))
        draw.line((x + 91 * s, y - 58 * s, x + 120 * s, y - 58 * s), fill=line, width=max(2, int(4 * s)))
        return
    if glyph == "lock":
        draw.rounded_rectangle((x - 76 * s, y - 5 * s, x + 76 * s, y + 95 * s), radius=int(16 * s), fill=pale, outline=line, width=width)
        draw.arc((x - 48 * s, y - 88 * s, x + 48 * s, y + 30 * s), 180, 360, fill=line, width=max(6, int(12 * s)))
        draw.ellipse((x - 8 * s, y + 26 * s, x + 8 * s, y + 42 * s), fill=line)
        draw.line((x, y + 40 * s, x, y + 63 * s), fill=line, width=max(4, int(8 * s)))
        return
    if glyph == "database":
        draw.ellipse((x - 92 * s, y - 92 * s, x + 92 * s, y - 42 * s), fill=(233, 241, 251, 255), outline=line, width=width)
        draw.rectangle((x - 92 * s, y - 68 * s, x + 92 * s, y + 70 * s), fill=(243, 247, 253, 255), outline=line, width=width)
        draw.arc((x - 92 * s, y + 42 * s, x + 92 * s, y + 98 * s), 0, 180, fill=line, width=width)
        draw.arc((x - 92 * s, y - 16 * s, x + 92 * s, y + 39 * s), 0, 180, fill=_alpha(color, 220), width=max(3, int(5 * s)))
        draw.arc((x - 92 * s, y - 72 * s, x + 92 * s, y - 15 * s), 0, 180, fill=_alpha(color, 180), width=max(3, int(5 * s)))
        return
    if glyph == "pipeline":
        _draw_network(draw, x, y, s * 0.75, color, progress)
        for index, px in enumerate((x - 88 * s, x, x + 88 * s)):
            draw.rounded_rectangle((px - 31 * s, y - 24 * s, px + 31 * s, y + 24 * s), radius=int(10 * s), fill=pale, outline=line, width=width)
            if index < 2:
                draw.line((px + 33 * s, y, px + 54 * s, y), fill=_alpha((35, 145, 130), 255), width=width)
                draw.polygon([(px + 50 * s, y - 10 * s), (px + 50 * s, y + 10 * s), (px + 62 * s, y)], fill=_alpha((35, 145, 130), 255))
        return
    if glyph == "ram":
        draw.rounded_rectangle((x - 110 * s, y - 54 * s, x + 110 * s, y + 54 * s), radius=int(12 * s), fill=pale, outline=line, width=width)
        for index in range(5):
            px = x - 78 * s + index * 39 * s
            draw.rectangle((px, y - 24 * s, px + 24 * s, y + 24 * s), fill=_alpha((216, 231, 249), 255), outline=line, width=max(2, int(3 * s)))
            draw.line((px + 10 * s, y + 54 * s, px + 10 * s, y + 70 * s), fill=line, width=max(2, int(4 * s)))
        return
    if glyph == "board":
        _draw_network(draw, x, y, s * 0.75, color, progress)
        draw.rounded_rectangle((x - 120 * s, y - 90 * s, x + 120 * s, y + 90 * s), radius=int(20 * s), outline=line, width=width)
        return
    if glyph == "fingerprint":
        for index in range(5):
            radius = (35 + index * 13) * s
            draw.arc((x - radius, y - radius, x + radius, y + radius), 195, 345, fill=_alpha(color, max(50, int(255 * progress))), width=max(3, int(5 * s)))
        draw.arc((x - 20 * s, y - 14 * s, x + 24 * s, y + 76 * s), 20, 160, fill=_alpha(color, 255), width=max(3, int(5 * s)))
        return
    if glyph == "arm":
        draw.rounded_rectangle((x - 112 * s, y + 68 * s, x - 42 * s, y + 96 * s), radius=int(10 * s), fill=pale, outline=line, width=width)
        draw.line((x - 80 * s, y + 65 * s, x - 28 * s, y + 5 * s, x + 34 * s, y - 52 * s, x + 72 * s, y - 16 * s), fill=line, width=max(10, int(20 * s)), joint="curve")
        for px, py in ((x - 28 * s, y + 5 * s), (x + 34 * s, y - 52 * s)):
            r = 15 * s
            draw.ellipse((px - r, py - r, px + r, py + r), fill=_alpha((220, 235, 252), 255), outline=line, width=width)
        draw.line((x + 70 * s, y - 16 * s, x + 98 * s, y - 42 * s), fill=_alpha((35, 145, 130), 255), width=max(4, int(8 * s)))
        draw.line((x + 70 * s, y - 16 * s, x + 98 * s, y + 10 * s), fill=_alpha((35, 145, 130), 255), width=max(4, int(8 * s)))
        return
    if glyph in {"car", "drone"}:
        if glyph == "car":
            draw.rounded_rectangle((x - 104 * s, y - 25 * s, x + 104 * s, y + 50 * s), radius=int(22 * s), fill=pale, outline=line, width=width)
            draw.polygon([(x - 58 * s, y - 25 * s), (x - 24 * s, y - 72 * s), (x + 48 * s, y - 72 * s), (x + 82 * s, y - 25 * s)], fill=_alpha((221, 235, 251), 255), outline=line)
            for px in (x - 62 * s, x + 62 * s):
                r = 19 * s
                draw.ellipse((px - r, y + 30 * s - r, px + r, y + 30 * s + r), fill=_alpha((65, 81, 105), 255))
            if progress > 0.3:
                draw.arc((x - 35 * s, y - 118 * s, x + 35 * s, y - 48 * s), 205, 335, fill=_alpha((35, 145, 130), 220), width=width)
        else:
            draw.rounded_rectangle((x - 30 * s, y - 20 * s, x + 30 * s, y + 20 * s), radius=int(10 * s), fill=pale, outline=line, width=width)
            for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
                draw.line((x + dx * 22 * s, y + dy * 15 * s, x + dx * 96 * s, y + dy * 65 * s), fill=line, width=max(4, int(8 * s)))
                draw.ellipse((x + dx * 86 * s, y + dy * 58 * s, x + dx * 105 * s, y + dy * 77 * s), fill=_alpha((35, 145, 130), 255))
        return
    if glyph in {"laptop", "watch", "headset"}:
        if glyph == "laptop":
            draw.rounded_rectangle((x - 94 * s, y - 74 * s, x + 94 * s, y + 48 * s), radius=int(13 * s), fill=pale, outline=line, width=width)
            draw.rectangle((x - 76 * s, y - 56 * s, x + 76 * s, y + 30 * s), fill=_alpha((222, 237, 255), 255))
            draw.polygon([(x - 112 * s, y + 50 * s), (x + 112 * s, y + 50 * s), (x + 88 * s, y + 70 * s), (x - 88 * s, y + 70 * s)], fill=_alpha((208, 221, 240), 255), outline=line)
        elif glyph == "watch":
            draw.rounded_rectangle((x - 38 * s, y - 113 * s, x + 38 * s, y + 113 * s), radius=int(18 * s), fill=_alpha((216, 229, 245), 255), outline=line, width=width)
            draw.rounded_rectangle((x - 72 * s, y - 58 * s, x + 72 * s, y + 58 * s), radius=int(24 * s), fill=pale, outline=line, width=width)
            draw.ellipse((x - 19 * s, y - 19 * s, x + 19 * s, y + 19 * s), outline=_alpha((35, 145, 130), 255), width=max(3, int(6 * s)))
        else:
            draw.arc((x - 91 * s, y - 78 * s, x + 91 * s, y + 93 * s), 180, 360, fill=line, width=max(10, int(19 * s)))
            draw.rounded_rectangle((x - 104 * s, y - 14 * s, x - 53 * s, y + 58 * s), radius=int(17 * s), fill=pale, outline=line, width=width)
            draw.rounded_rectangle((x + 53 * s, y - 14 * s, x + 104 * s, y + 58 * s), radius=int(17 * s), fill=pale, outline=line, width=width)
        return
    if glyph in {"satellite", "sensors"}:
        if glyph == "satellite":
            draw.rounded_rectangle((x - 36 * s, y - 34 * s, x + 36 * s, y + 34 * s), radius=int(8 * s), fill=pale, outline=line, width=width)
            draw.line((x - 36 * s, y - 34 * s, x - 75 * s, y - 73 * s), fill=line, width=width)
            draw.line((x + 36 * s, y + 34 * s, x + 75 * s, y + 73 * s), fill=line, width=width)
            for px, py in ((x - 104 * s, y - 91 * s), (x + 104 * s, y + 91 * s)):
                draw.rectangle((px - 29 * s, py - 22 * s, px + 29 * s, py + 22 * s), fill=_alpha((220, 235, 252), 255), outline=line, width=max(3, int(5 * s)))
            draw.arc((x - 112 * s, y - 112 * s, x + 112 * s, y + 112 * s), 200, 290, fill=_alpha((35, 145, 130), 255), width=width)
        else:
            draw.ellipse((x - 43 * s, y - 43 * s, x + 43 * s, y + 43 * s), fill=pale, outline=line, width=width)
            for angle in range(0, 360, 60):
                rad = math.radians(angle)
                ex, ey = x + math.cos(rad) * 93 * s, y + math.sin(rad) * 93 * s
                draw.line((x, y, ex, ey), fill=_alpha((35, 145, 130), 210), width=max(3, int(5 * s)))
                draw.ellipse((ex - 8 * s, ey - 8 * s, ex + 8 * s, ey + 8 * s), fill=_alpha(color, 255))
        return
    if glyph == "home":
        draw.polygon([(x - 100 * s, y - 15 * s), (x, y - 103 * s), (x + 100 * s, y - 15 * s)], fill=_alpha((222, 237, 255), 255), outline=line)
        draw.rectangle((x - 74 * s, y - 16 * s, x + 74 * s, y + 83 * s), fill=pale, outline=line, width=width)
        draw.rectangle((x - 18 * s, y + 23 * s, x + 18 * s, y + 83 * s), fill=_alpha((211, 226, 246), 255), outline=line, width=max(2, int(4 * s)))
        draw.ellipse((x + 47 * s, y - 76 * s, x + 63 * s, y - 60 * s), fill=_alpha((35, 145, 130), 255))
        return
    if glyph == "rocket":
        draw.rounded_rectangle((x - 32 * s, y - 88 * s, x + 32 * s, y + 56 * s), radius=int(30 * s), fill=pale, outline=line, width=width)
        draw.polygon([(x, y - 120 * s), (x - 30 * s, y - 72 * s), (x + 30 * s, y - 72 * s)], fill=_alpha((219, 233, 250), 255), outline=line)
        draw.ellipse((x - 11 * s, y - 35 * s, x + 11 * s, y - 13 * s), fill=_alpha((35, 145, 130), 255))
        draw.polygon([(x - 32 * s, y + 12 * s), (x - 66 * s, y + 47 * s), (x - 32 * s, y + 43 * s)], fill=_alpha(color, 255))
        draw.polygon([(x + 32 * s, y + 12 * s), (x + 66 * s, y + 47 * s), (x + 32 * s, y + 43 * s)], fill=_alpha(color, 255))
        return
    if glyph == "coins":
        for index in range(3):
            cx = x - 44 * s + index * 44 * s
            top = y - (35 + index % 2 * 18) * s
            draw.ellipse((cx - 29 * s, top - 14 * s, cx + 29 * s, top + 14 * s), fill=_alpha((241, 195, 99), 255), outline=_alpha((167, 112, 31), 255), width=max(2, int(4 * s)))
            draw.rectangle((cx - 29 * s, top, cx + 29 * s, top + 60 * s), fill=_alpha((239, 207, 135), 255), outline=_alpha((167, 112, 31), 255), width=max(2, int(4 * s)))
            draw.ellipse((cx - 29 * s, top + 44 * s, cx + 29 * s, top + 72 * s), fill=_alpha((241, 195, 99), 255), outline=_alpha((167, 112, 31), 255), width=max(2, int(4 * s)))
        return
    if glyph == "versus":
        draw.ellipse((x - 100 * s, y - 73 * s, x - 4 * s, y + 23 * s), fill=_alpha((224, 237, 253), 255), outline=line, width=width)
        draw.ellipse((x + 4 * s, y - 73 * s, x + 100 * s, y + 23 * s), fill=_alpha((232, 224, 249), 255), outline=_alpha((127, 99, 183), 255), width=width)
        draw.text((x, y + 31 * s), "VS", font=graphics.load_font("bold", max(10, int(28 * s))), fill=line, anchor="mm")
        return
    if glyph == "handshake":
        draw.line((x - 93 * s, y - 24 * s, x - 25 * s, y + 23 * s, x + 12 * s, y - 5 * s, x + 84 * s, y + 32 * s), fill=line, width=max(12, int(23 * s)), joint="curve")
        draw.line((x - 45 * s, y + 6 * s, x - 7 * s, y - 25 * s, x + 40 * s, y + 7 * s), fill=_alpha((35, 145, 130), 255), width=max(11, int(20 * s)), joint="curve")
        draw.line((x - 68 * s, y - 56 * s, x - 35 * s, y - 78 * s, x - 8 * s, y - 48 * s), fill=line, width=max(10, int(18 * s)))
        draw.line((x + 48 * s, y - 65 * s, x + 76 * s, y - 45 * s, x + 92 * s, y - 17 * s), fill=line, width=max(10, int(18 * s)))
        return


def _draw_mascot(draw: ImageDraw.ImageDraw, pose: str, x: int, y: int, s: float, color: tuple[int, int, int], progress: float) -> None:
    """One stable robot silhouette; pose changes only its arms, eyes, and props."""
    navy = (37, 53, 78, 255)
    blue = _alpha(color, 255)
    white = (250, 252, 255, 255)
    width = max(4, int(7 * s))
    head_y = y - 36 * s
    arm_left = (x - 62 * s, y + 43 * s)
    arm_right = (x + 62 * s, y + 43 * s)
    if pose == "mascot_pointing_left":
        arm_left = (x - 142 * s, y - 3 * s)
    elif pose == "mascot_pointing_right":
        arm_right = (x + 142 * s, y - 3 * s)
    elif pose in {"mascot_thinking", "mascot_surprised"}:
        arm_right = (x + 85 * s, y - 62 * s)
    elif pose == "mascot_celebrating":
        arm_left, arm_right = (x - 92 * s, y - 100 * s), (x + 92 * s, y - 100 * s)
    elif pose == "mascot_presenting_stats":
        arm_right = (x + 108 * s, y - 33 * s)
    draw.line((x - 56 * s, y + 24 * s, *arm_left), fill=navy, width=max(12, int(25 * s)))
    draw.line((x + 56 * s, y + 24 * s, *arm_right), fill=navy, width=max(12, int(25 * s)))
    draw.ellipse((arm_left[0] - 13 * s, arm_left[1] - 13 * s, arm_left[0] + 13 * s, arm_left[1] + 13 * s), fill=blue)
    draw.ellipse((arm_right[0] - 13 * s, arm_right[1] - 13 * s, arm_right[0] + 13 * s, arm_right[1] + 13 * s), fill=blue)
    draw.rounded_rectangle((x - 72 * s, y - 2 * s, x + 72 * s, y + 118 * s), radius=int(31 * s), fill=white, outline=navy, width=width)
    draw.rounded_rectangle((x - 32 * s, y + 107 * s, x - 5 * s, y + 146 * s), radius=int(10 * s), fill=blue)
    draw.rounded_rectangle((x + 5 * s, y + 107 * s, x + 32 * s, y + 146 * s), radius=int(10 * s), fill=blue)
    draw.rounded_rectangle((x - 105 * s, head_y - 91 * s, x + 105 * s, head_y + 70 * s), radius=int(51 * s), fill=white, outline=navy, width=width)
    draw.line((x, head_y - 92 * s, x, head_y - 116 * s), fill=navy, width=width)
    draw.ellipse((x - 9 * s, head_y - 126 * s, x + 9 * s, head_y - 108 * s), fill=blue)
    eye_y = head_y - 8 * s
    eye_r = 9 * s if pose != "mascot_surprised" else 13 * s
    for eye_x in (x - 38 * s, x + 38 * s):
        draw.ellipse((eye_x - eye_r, eye_y - eye_r, eye_x + eye_r, eye_y + eye_r), fill=blue)
    if pose == "mascot_thinking":
        draw.arc((x - 23 * s, head_y + 5 * s, x + 24 * s, head_y + 36 * s), 185, 345, fill=navy, width=width)
        draw.ellipse((x + 99 * s, head_y - 100 * s, x + 139 * s, head_y - 60 * s), fill=(244, 238, 255, 255), outline=_alpha((127, 99, 183), 255), width=max(2, int(4 * s)))
        draw.text((x + 119 * s, head_y - 80 * s), "?", font=graphics.load_font("bold", max(12, int(25 * s))), fill=_alpha((127, 99, 183), 255), anchor="mm")
    elif pose == "mascot_surprised":
        draw.ellipse((x - 12 * s, head_y + 13 * s, x + 12 * s, head_y + 37 * s), outline=navy, width=width)
    else:
        draw.arc((x - 25 * s, head_y + 3 * s, x + 25 * s, head_y + 35 * s), 10, 170, fill=navy, width=width)
    if pose == "mascot_working_laptop":
        draw.rounded_rectangle((x - 65 * s, y + 61 * s, x + 65 * s, y + 112 * s), radius=int(9 * s), fill=_alpha((222, 237, 255), 255), outline=navy, width=max(2, int(4 * s)))
    elif pose == "mascot_presenting_stats":
        draw.rounded_rectangle((x + 98 * s, y - 98 * s, x + 164 * s, y - 39 * s), radius=int(8 * s), fill=white, outline=navy, width=max(2, int(4 * s)))
        draw.line((x + 108 * s, y - 54 * s, x + 122 * s, y - 69 * s, x + 134 * s, y - 61 * s, x + 151 * s, y - 83 * s), fill=_alpha((35, 145, 130), 255), width=max(2, int(4 * s)))
    elif pose == "mascot_holding_tech":
        draw.rounded_rectangle((x + 103 * s, y - 50 * s, x + 145 * s, y - 3 * s), radius=int(6 * s), fill=_alpha((222, 237, 255), 255), outline=navy, width=max(2, int(4 * s)))
    elif pose == "mascot_explaining":
        draw.ellipse((x + 104 * s, head_y - 91 * s, x + 133 * s, head_y - 62 * s), fill=_alpha((236, 243, 255), 255), outline=navy, width=max(2, int(3 * s)))


def _draw_glyph(image: Image.Image, asset: StickerAsset, progress: float, *, opacity: int = 255) -> None:
    draw = ImageDraw.Draw(image, "RGBA")
    width, height = image.size
    center_x, center_y = width / 2, height / 2
    scale = min(width, height) / 300.0
    color = (46, 123, 255)
    if asset.sticker_id == "gpu" or asset.sticker_id == "graphics_card":
        color = (92, 83, 176)
    if asset.sticker_id in {"growth", "revenue", "investment"}:
        color = (38, 147, 127)
    if asset.glyph.startswith("mascot_"):
        _draw_mascot(draw, asset.glyph, center_x, center_y + 3 * scale, scale * 0.85, color, progress)
    else:
        _draw_simple(draw, asset.glyph, center_x, center_y, scale, color, progress)
    if opacity < 255:
        alpha = image.getchannel("A").point(lambda value: value * opacity // 255)
        image.putalpha(alpha)


def _draw_sequence(image: Image.Image, sequence_id: str, progress: float, opacity: int) -> None:
    asset_ids = SEQUENCE_ASSETS.get(sequence_id)
    if not asset_ids:
        return
    draw = ImageDraw.Draw(image, "RGBA")
    width, height = image.size
    y = height * 0.48
    icon_size = int(min(width, height) * 0.34)
    centers = [width * ratio for ratio in (0.2, 0.5, 0.8)]
    for index, (asset_id, center_x) in enumerate(zip(asset_ids, centers)):
        threshold = index / len(asset_ids)
        reveal = _ease((progress - threshold) / 0.32)
        if reveal <= 0:
            continue
        if index:
            left = centers[index - 1] + icon_size * 0.34
            right = center_x - icon_size * 0.34
            draw.line((left, y, right, y), fill=(46, 123, 255, int(opacity * reveal)), width=max(3, width // 70))
            packet_x = left + (right - left) * min(1.0, max(0.0, progress * len(asset_ids) - index + 1))
            r = max(3, width * 0.012)
            draw.ellipse(
                (packet_x - r, y - r, packet_x + r, y + r),
                fill=(35, 145, 130, int(opacity * reveal)),
            )
        tile_size = int(icon_size * min(1.0, 0.52 + reveal * 0.48))
        icon = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
        _draw_glyph(icon, STICKERS[asset_id], reveal, opacity=int(opacity * reveal))
        image.alpha_composite(icon, (int(center_x - tile_size / 2), int(y - tile_size / 2)))
    labels = {
        "ai_training": ("DATA", "CHIP", "NETWORK"),
        "cloud_data_flow": ("CLOUD", "SERVERS", "DATA"),
        "cybersecurity": ("DATA", "ENCRYPT", "PROTECT"),
        "wireless_device": ("DEVICE", "SIGNAL", "HOME"),
        "robotics_automation": ("ROBOT", "ARM", "MOTION"),
        "database_flow": ("STORE", "MOVE", "SERVE"),
        "growth_chart": ("INPUT", "METRIC", "GROWTH"),
    }.get(sequence_id, ("INPUT", "PROCESS", "OUTPUT"))
    font = graphics.load_font("mono", max(10, int(width * 0.035)))
    for center_x, label in zip(centers, labels):
        draw.text(
            (center_x, height * 0.78),
            label,
            font=font,
            fill=(87, 105, 132, opacity),
            anchor="mm",
        )


def frame_progress(animation_type: str, elapsed: float, animation_duration: float) -> tuple[float, float, float]:
    """Return visual progress, alpha, and small sprite-local vertical offset."""
    duration = max(0.1, animation_duration)
    t = max(0.0, min(1.0, elapsed / duration))
    eased = _ease(t)
    alpha = 255
    offset_y = 0.0
    if animation_type == "fade_in":
        alpha = int(255 * eased)
    elif animation_type == "scale_in":
        eased = 0.2 + 0.8 * eased
        alpha = int(255 * min(1.0, t * 5 + 0.2))
    elif animation_type == "pop_bounce":
        eased = 1.0 - 0.22 * math.sin(min(1.0, t * 1.4) * math.pi) * (1.0 - t)
        alpha = int(255 * min(1.0, t * 8 + 0.1))
    elif animation_type == "slide_in":
        eased = 0.25 + 0.75 * eased
        offset_y = 34 * (1.0 - _ease(t))
        alpha = int(255 * min(1.0, t * 6 + 0.15))
    elif animation_type == "float":
        eased = 1.0
        offset_y = math.sin(elapsed * math.tau / 2.4) * 9
    elif animation_type == "rotate":
        eased = 1.0
    elif animation_type == "pulse":
        eased = 1.0 + 0.035 * math.sin(elapsed * math.tau / 1.1)
    elif animation_type == "draw_on":
        eased = _ease(min(1.0, t * 1.4))
    elif animation_type == "glow_emphasis":
        eased = 1.0
    elif animation_type == "connection":
        eased = _ease(min(1.0, t * 1.25))
    elif animation_type == "fade_out":
        eased = 1.0
        alpha = int(255 * (1.0 - _ease(t)))
    elif animation_type == "none":
        eased = 1.0
    return max(0.1, eased), max(0, min(255, alpha)), offset_y


def render_sticker_frame(
    sticker_id: str,
    animation_type: str,
    elapsed_ms: int,
    animation_duration_ms: int,
    size: int = 384,
    optional_label: str = "",
    sequence_id: str = "none",
) -> Image.Image:
    """Draw one transparent, deterministic frame for a catalogue asset."""
    asset = STICKERS.get(sticker_id)
    if asset is None:
        raise ValueError(f"Unknown sticker id: {sticker_id}")
    if animation_type not in ANIMATION_TYPES:
        raise ValueError(f"Unsupported sticker animation: {animation_type}")
    if sequence_id not in SEQUENCE_TYPES:
        raise ValueError(f"Unsupported sticker sequence: {sequence_id}")
    elapsed = max(0, elapsed_ms) / 1000
    duration = max(100, animation_duration_ms) / 1000
    progress, alpha, offset = frame_progress(animation_type, elapsed, duration)
    canvas_size = max(96, min(1024, int(size)))
    supersample = 2
    working_size = canvas_size * supersample
    image = Image.new("RGBA", (working_size, working_size), (0, 0, 0, 0))

    # A quiet, editorial card gives the vector art contrast on both footage and graphics.
    card_margin = int(12 * supersample)
    card_bounds = (card_margin, card_margin, working_size - card_margin, working_size - card_margin)
    shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rounded_rectangle(
        (card_bounds[0] + 3, card_bounds[1] + 7, card_bounds[2] + 3, card_bounds[3] + 7),
        radius=48 * supersample,
        fill=(22, 38, 61, int(alpha * 0.13)),
    )
    image = Image.alpha_composite(image, shadow.filter(ImageFilter.GaussianBlur(8 * supersample)))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.rounded_rectangle(card_bounds, radius=48 * supersample, fill=(255, 255, 255, alpha), outline=(222, 230, 241, alpha), width=2 * supersample)

    scale_factor = progress if animation_type in {"scale_in", "pop_bounce"} else 1.0
    glyph_size = max(96, int(working_size * 0.82 * min(1.15, scale_factor)))
    glyph_layer = Image.new("RGBA", (glyph_size, glyph_size), (0, 0, 0, 0))
    if sequence_id == "none":
        _draw_glyph(glyph_layer, asset, progress, opacity=alpha)
    else:
        _draw_sequence(glyph_layer, sequence_id, progress, alpha)
    glyph_layer = glyph_layer.rotate(
        math.sin(elapsed * 2.0) * 4 if animation_type == "rotate" else 0,
        resample=Image.Resampling.BICUBIC,
        center=(glyph_size / 2, glyph_size / 2),
    )
    if animation_type == "glow_emphasis":
        glow = glyph_layer.getchannel("A").filter(ImageFilter.GaussianBlur(13 * supersample))
        glow_layer = Image.new("RGBA", glyph_layer.size, (84, 146, 238, 0))
        glow_strength = 0.24 + 0.15 * math.sin(elapsed * 5)
        glow_layer.putalpha(glow.point(lambda value: int(value * glow_strength)))
        image.alpha_composite(glow_layer, ((working_size - glyph_size) // 2, (working_size - glyph_size) // 2))
    placement = ((working_size - glyph_size) // 2, (working_size - glyph_size) // 2)
    if abs(offset) > 0.1:
        placement = (placement[0], placement[1] + int(offset * supersample))
    image.alpha_composite(glyph_layer, placement)
    if optional_label:
        draw = ImageDraw.Draw(image, "RGBA")
        label = " ".join(str(optional_label).split())[:40]
        font_size = max(14, int(18 * supersample))
        font = graphics.load_font("demi", font_size)
        max_width = working_size - 56 * supersample
        while font_size > 18 and draw.textlength(label, font=font) > max_width:
            font_size -= 2
            font = graphics.load_font("demi", font_size)
        draw.rounded_rectangle(
            (28 * supersample, working_size - 77 * supersample, working_size - 28 * supersample, working_size - 25 * supersample),
            radius=18 * supersample,
            fill=(246, 249, 253, int(alpha * 0.96)),
            outline=(218, 228, 241, alpha),
            width=2 * supersample,
        )
        draw.text(
            (working_size / 2, working_size - 51 * supersample),
            label,
            font=font,
            fill=(35, 53, 78, alpha),
            anchor="mm",
        )
    return image.resize((canvas_size, canvas_size), Image.Resampling.LANCZOS)


def frame_cache_key(metadata: VisualMetadata, *, size: int, fps: int, duration: float) -> str:
    return digest(
        "|".join(
            (
                "sticker-v2",
                metadata.sticker_id,
                metadata.animation_type,
                str(metadata.animation_duration),
                str(metadata.entrance_time),
                str(metadata.exit_time),
                metadata.screen_position,
                str(metadata.scale),
                metadata.optional_label,
                metadata.sequence_id,
                str(size),
                str(fps),
                f"{duration:.3f}",
            )
        ),
        20,
    )


def visible_at(metadata: VisualMetadata, time_seconds: float, duration: float) -> bool:
    if not metadata.enabled or metadata.sticker_id == "none":
        return False
    start = max(0.0, min(duration, metadata.entrance_time))
    end = max(start, min(duration, metadata.exit_time))
    return start <= time_seconds <= end


def position_expressions(position: str, *, landscape: bool) -> tuple[str, str]:
    """FFmpeg overlay expressions kept inside headline/caption-safe regions."""
    horizontal = "left" if position.endswith("_left") else "right" if position.endswith("_right") else "center"
    vertical = "top" if position.startswith("upper_") else "bottom" if position.startswith("lower_") else "middle"
    x_expr = {"left": "W*0.075", "center": "(W-w)/2", "right": "W-w-W*0.075"}[horizontal]
    if vertical == "top":
        y_expr = "H*0.27" if not landscape else "H*0.24"
    elif vertical == "bottom":
        y_expr = "H*0.39" if not landscape else "H*0.47"
    else:
        y_expr = "H*0.35" if not landscape else "H*0.34"
    return x_expr, y_expr


def sticker_bounds(
    position: str,
    *,
    width: int,
    height: int,
    scale: float,
) -> tuple[int, int, int]:
    size = max(96, int(min(width, height) * 0.28 * scale))
    _, y_expr = position_expressions(position, landscape=width > height)
    horizontal = "left" if position.endswith("_left") else "right" if position.endswith("_right") else "center"
    x = (
        int(width * 0.075)
        if horizontal == "left"
        else width - size - int(width * 0.075)
        if horizontal == "right"
        else (width - size) // 2
    )
    y = int(height * float(y_expr.split("*")[1]))
    return x, y, size


def frame_sequence_signature(metadata: VisualMetadata, *, width: int, height: int, fps: int, duration: float) -> str:
    sprite_size = sticker_bounds(
        metadata.screen_position,
        width=width,
        height=height,
        scale=metadata.scale,
    )[2]
    return frame_cache_key(metadata, size=sprite_size, fps=fps, duration=duration)


def preview_gif_bytes(
    sticker_id: str,
    animation_type: str,
    sequence_id: str = "none",
) -> bytes:
    if sticker_id not in STICKERS:
        raise ValueError(f"Unknown sticker id: {sticker_id}")
    if animation_type not in ANIMATION_TYPES:
        raise ValueError(f"Unsupported sticker animation: {animation_type}")
    if sequence_id not in SEQUENCE_TYPES:
        raise ValueError(f"Unsupported sticker sequence: {sequence_id}")
    duration_ms = 1400
    raw_frames = [
        render_sticker_frame(
            sticker_id,
            animation_type,
            index * 70,
            duration_ms,
            240,
            "",
            sequence_id,
        )
        for index in range(20)
    ]
    frames: list[Image.Image] = []
    for frame in raw_frames:
        paletted = frame.convert("RGB").quantize(colors=255)
        transparent_mask = frame.getchannel("A").point(
            lambda value: 255 if value < 32 else 0
        )
        paletted.paste(255, mask=transparent_mask)
        palette = paletted.getpalette() or []
        palette.extend([0] * (768 - len(palette)))
        paletted.putpalette(palette[:768])
        paletted.info["transparency"] = 255
        frames.append(paletted)
    output = BytesIO()
    frames[0].save(
        output,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=70,
        loop=0,
        disposal=2,
        transparency=255,
        optimize=False,
    )
    return output.getvalue()
