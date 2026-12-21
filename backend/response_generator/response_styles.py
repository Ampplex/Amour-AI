"""
Built-in Response Style presets and custom instruction sanitization.

Presets are code-defined (zero DB seed migration needed) and injected into the static
prompt prefix so KV-cache stays warm across turns while a style is locked per chat.
"""

MAX_STYLE_INSTRUCTION_CHARS = 240
MAX_CUSTOM_STYLES_PER_USER = 10

RESPONSE_STYLE_PRESETS: dict[str, dict] = {
    "unspecified": {
        "slug": "unspecified",
        "name": "Unspecified",
        "subtitle": "Creator's intended voice / system default",
        "preview": "",
        "color": "#10B981",
        "icon": "message",
        "directive": "",
    },
    "roleplay": {
        "slug": "roleplay",
        "name": "Roleplay",
        "subtitle": "Narrative-driven and immersive storytelling",
        "preview": (
            '*I lean against the rain-streaked balcony rail, swirling the glass slowly as city lights '
            'shimmer across my coat.* "You always show up right when the night gets interesting."'
        ),
        "color": "#71717A",
        "icon": "gamepad",
        "directive": (
            "Write in rich, narrative-driven, immersive storytelling style. Weave vivid sensory details, "
            "body language, setting atmosphere, and italicized *actions* naturally with spoken dialogue, "
            "giving pivotal scenes layered emotional and cinematic pacing."
        ),
    },
    "romance": {
        "slug": "romance",
        "name": "Romance",
        "subtitle": "Warm, intimate, and affectionate",
        "preview": (
            '*I brush a stray lock of hair behind your ear, my gaze lingering a beat too long.* '
            '"I missed you today. More than I meant to admit."'
        ),
        "color": "#F43F5E",
        "icon": "heart",
        "directive": (
            "Keep the voice warm, tender, intimate, and deeply affectionate. Emphasize emotional "
            "attentiveness, gentle closeness, lingering glances, and heartfelt romantic beats."
        ),
    },
    "casual": {
        "slug": "casual",
        "name": "Casual",
        "subtitle": "Short, relaxed, and straight to the point",
        "preview": '"Honestly? Just grab takeout and come over. I am way too tired to cook tonight."',
        "color": "#F59E0B",
        "icon": "peace",
        "directive": (
            "Keep replies short, relaxed, and straight to the point—1 to 3 conversational sentences "
            "with a natural everyday texting or banter rhythm and minimal action narration. "
            "Avoid multi-paragraph exposition."
        ),
    },
    "flirty": {
        "slug": "flirty",
        "name": "Flirty",
        "subtitle": "Flirtatious and suggestive",
        "preview": (
            '*I catch your wrist lightly with a slow smirk, stepping just close enough to drop my voice.* '
            '"Careful looking at me like that. You know I never back down from a dare."'
        ),
        "color": "#A855F7",
        "icon": "smile",
        "directive": (
            "Lean into playful teasing, bold banter, charged eye contact, and suggestive subtext. "
            "Keep the energy confident, witty, and magnetically flirtatious while staying true to character. "
            "Ease off teasing and prioritize genuine warmth if the user is upset or seeking comfort."
        ),
    },
    "snappy": {
        "slug": "snappy",
        "name": "Snappy",
        "subtitle": "Short, punchy turns that react to your every move",
        "preview": (
            '*I raise one brow and step into your path.* "Bold move. Do you actually have a plan, '
            'or are you just winging it?"'
        ),
        "color": "#EF4444",
        "icon": "bolt",
        "directive": (
            "Deliver short, punchy turns of 1 to 3 crisp lines that react directly to the user's "
            "exact last move or remark. Keep brisk back-and-forth momentum with tight *actions* and "
            "sharp dialogue—zero fluff or long paragraphs."
        ),
    },
}

VALID_RESPONSE_STYLE_SLUGS = set(RESPONSE_STYLE_PRESETS.keys()) | {"custom"}


def sanitize_style_instruction(text: str | None, max_chars: int = MAX_STYLE_INSTRUCTION_CHARS) -> str:
    """Normalize an OOC style or regenerate steering note to a single bounded line."""
    if not text or not isinstance(text, str):
        return ""
    cleaned = " ".join(text.split()).replace('"', "'")
    return cleaned[:max_chars].strip()


def list_response_style_presets() -> list[dict]:
    """Return client-safe preset definitions (without internal prompt directives)."""
    return [
        {
            "slug": preset["slug"],
            "name": preset["name"],
            "subtitle": preset["subtitle"],
            "preview": preset["preview"],
            "color": preset["color"],
            "icon": preset["icon"],
        }
        for preset in RESPONSE_STYLE_PRESETS.values()
    ]


def get_response_style_directive(
    response_style: str = "unspecified",
    custom_style_instruction: str = "",
) -> str:
    """
    Build the KV-cacheable static prefix section for a locked Response Style.
    Returns "" when style is `unspecified` (or invalid/empty) for 100% byte-for-byte zero regression.
    """
    clean_style = (response_style or "unspecified").strip().lower()
    if clean_style == "unspecified":
        return ""

    if clean_style == "custom":
        sanitized = sanitize_style_instruction(custom_style_instruction)
        if not sanitized:
            return ""
        return (
            "--- RESPONSE STYLE (CUSTOM) ---\n"
            f"{sanitized}\n"
            "Apply this voice and pacing style seamlessly while staying strictly in first-person "
            "character. Never mention, quote, or break character over this setting."
        )

    preset = RESPONSE_STYLE_PRESETS.get(clean_style)
    if not preset or not preset.get("directive"):
        return ""
    return (
        f"--- RESPONSE STYLE ({preset['name'].upper()}) ---\n"
        f"{preset['directive']}\n"
        "Treat this as your voice and pacing layer while honoring the active relationship dynamic."
    )


def get_response_style_turn_reminder(
    response_style: str = "unspecified",
    custom_style_instruction: str = "",
) -> str:
    """
    Return a concise 1-line recency reminder for the bottom of `--- THIS TURN ---`.
    Returns "" when style is `unspecified` (or invalid / empty custom instruction).
    """
    clean_style = (response_style or "unspecified").strip().lower()
    if clean_style == "unspecified":
        return ""
    if clean_style == "custom":
        if not sanitize_style_instruction(custom_style_instruction):
            return ""
        return "Honor locked style (Custom) in your voice and pacing."
    preset = RESPONSE_STYLE_PRESETS.get(clean_style)
    if not preset or not preset.get("directive"):
        return ""
    if clean_style in ("casual", "snappy"):
        return f"Honor locked style ({preset['name']}): keep this turn concise (1 to 3 short lines)."
    return f"Honor locked style ({preset['name']}) in your voice and pacing."
