"""
Seeded taxonomy + hidden suggestion queue persona tagging powered by Amazon Bedrock (Llama 3.1 8B).

- One single Bedrock Converse call per persona (zero embeddings, zero vector infra).
- Assigns 1-4 active canonical Tag slugs strictly whitelisted against PostgreSQL.
- Preserves manual admin overrides (`PersonaTag.source == "manual"`).
- Records out-of-taxonomy `suggested_tags` silently as `Tag(is_active=False)` candidates
  and into `Persona.search_keywords` without polluting the live home feed filter bar.
"""

from functools import lru_cache
import json
import logging
import os
import re

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F

logger = logging.getLogger("amour.tag_service")

MAX_AUTO_TAGS = 4
MAX_SUGGESTED_TAGS = 2

SEED_TAGS: list[tuple[str, str, str, str]] = [
    # (slug, label, category, description)
    ("romance", "Romance", "genre", "Affectionate, tender, or passionate romantic focus"),
    ("slow-burn", "Slow Burn", "trope", "Gradual romantic tension building over time"),
    ("dark-romance", "Dark Romance", "genre", "Intense, dangerous, moody, or morally gray romance"),
    ("drama", "Drama", "genre", "High emotional stakes, secrets, or interpersonal tension"),
    ("mystery", "Mystery", "genre", "Enigmatic, secretive, or intrigue-driven backstory"),
    ("angst", "Angst", "genre", "Heartache, longing, emotional pain, or unresolved hurt"),
    ("fluff", "Fluff", "genre", "Sweet, cute, lighthearted, and wholesome vibes"),
    ("comfort", "Comfort", "genre", "Soothing, protective, reassuring, and emotionally warm"),
    ("fantasy", "Fantasy", "genre", "Supernatural, immortal, magical, or mythical world"),
    ("slice-of-life", "Slice of Life", "genre", "Grounded everyday moments, drives, cafés, or home life"),
    ("enemies-to-lovers", "Enemies to Lovers", "trope", "Real animosity, hostility, or rivalry before softening (NOT playful teasing between an existing couple)"),
    ("friends-to-lovers", "Friends to Lovers", "trope", "Close friends or childhood friends turning romantic"),
    ("second-chance", "Second Chance", "trope", "Reconnecting after a breakup, divorce, or long separation"),
    ("arranged-marriage", "Arranged Marriage", "trope", "Married by family or duty rather than falling in love first"),
    ("cold-softy", "Cold Softy", "trope", "Strictly icy, blunt, or aloof exterior with a soft core (NOT shy, sweet, or gentle)"),
    ("obsessive", "Obsessive", "trope", "Deeply fixated, possessive, or intensely devoted to the user"),
    ("college", "College", "trope", "University, student, classmate, or campus setting"),
    ("office-romance", "Office Romance", "trope", "Workplace, executive, boss, or coworker dynamic"),
    ("husband", "Husband", "role", "User's husband or spouse"),
    ("wife", "Wife", "role", "User's wife or spouse"),
    ("boyfriend", "Boyfriend", "role", "User's boyfriend or romantic male partner"),
    ("girlfriend", "Girlfriend", "role", "User's girlfriend or romantic female partner"),
    ("ex-partner", "Ex-Partner", "role", "Former spouse, ex-boyfriend, or ex-girlfriend"),
    ("mafia", "Mafia", "role", "Crime boss, syndicate, mobster, or underworld figure"),
    ("ceo", "CEO", "role", "Wealthy executive, billionaire, or demanding boss"),
    ("royalty", "Royalty", "role", "Prince, princess, noble, aristocrat, or lord"),
    ("military", "Military", "role", "Soldier, sergeant, officer, or armed forces"),
    ("rival", "Rival", "role", "Competitive, antagonistic, or teasing rival"),
    ("artist", "Artist", "role", "Painter, fine arts student, musician, writer, or creative"),
]

_ALIAS_MAP = {
    "slowburn": "slow-burn",
    "slow-paced-romance": "slow-burn",
    "slow-romance": "slow-burn",
    "darkromance": "dark-romance",
    "enemiestolovers": "enemies-to-lovers",
    "friendstolovers": "friends-to-lovers",
    "secondchance": "second-chance",
    "arrangedmarriage": "arranged-marriage",
    "sliceoflife": "slice-of-life",
    "coldceo": "ceo",
    "cold-ceo": "ceo",
    "executive": "ceo",
    "boss": "ceo",
    "mob": "mafia",
    "crime-boss": "mafia",
    "arranged-husband": "arranged-marriage",
    "ex-husband": "ex-partner",
    "ex-wife": "ex-partner",
    "ex": "ex-partner",
    "ex-boyfriend": "ex-partner",
    "ex-girlfriend": "ex-partner",
    "aristocrat": "royalty",
    "noble": "royalty",
    "prince": "royalty",
    "princess": "royalty",
    "soldier": "military",
    "sergeant": "military",
    "bf": "boyfriend",
    "gf": "girlfriend",
    "campus": "college",
    "university": "college",
    "student": "college",
    "classmate": "college",
    "painter": "artist",
    "musician": "artist",
    "possessive": "obsessive",
    "grumpy-sunshine": "cold-softy",
    "tsundere": "cold-softy",
    "brooding": "cold-softy",
    "soft-boy": "fluff",
    "workplace": "office-romance",
}

_STOP_KEYWORDS = {
    "ai",
    "ai-companion",
    "avatar",
    "bot",
    "boy",
    "character",
    "chat",
    "companion",
    "female",
    "girl",
    "human",
    "male",
    "man",
    "nsfw",
    "other",
    "person",
    "persona",
    "pornstar",
    "roleplay",
    "second",
    "sfw",
    "spicy",
    "story",
    "tag",
    "tags",
    "third",
    "first",
    "unknown",
    "woman",
}


def slugify_tag(raw: str) -> str:
    """Normalize any raw tag string into a clean lowercase hyphenated slug, applying known aliases."""
    if not raw or not isinstance(raw, str):
        return ""
    cleaned = re.sub(r"[#*_\"'`]+", "", raw.strip().lower())
    cleaned = re.sub(r"[\s_/]+", "-", cleaned)
    cleaned = re.sub(r"[^a-z0-9-]", "", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    if not cleaned:
        return ""
    if cleaned in _ALIAS_MAP:
        return _ALIAS_MAP[cleaned]
    compact = cleaned.replace("-", "")
    if compact in _ALIAS_MAP:
        return _ALIAS_MAP[compact]
    return cleaned[:48]


def _humanize_slug(slug: str) -> str:
    return " ".join(w.upper() if w == "ceo" else w.capitalize() for w in slug.split("-"))[:40]


@lru_cache(maxsize=4)
def _get_bedrock_client(region: str):
    import boto3
    from botocore.config import Config

    cfg = Config(
        connect_timeout=3,
        read_timeout=6,
        retries={"max_attempts": 1},
    )
    return boto3.client("bedrock-runtime", region_name=region, config=cfg)


def _call_bedrock_tag_llm(messages: list, max_tokens: int = 140, temperature: float = 0.1) -> str:
    region = (
        getattr(settings, "AWS_REGION", "")
        or os.environ.get("AWS_REGION", "us-west-2")
    ).strip()
    model_id = (
        getattr(settings, "BEDROCK_SMALL_MODEL_ID", "")
        or os.environ.get("BEDROCK_SMALL_MODEL_ID", "")
        or getattr(settings, "BEDROCK_CLASSIFIER_MODEL_ID", "")
        or os.environ.get("BEDROCK_CLASSIFIER_MODEL_ID", "meta.llama3-1-8b-instruct-v1:0")
    ).strip()
    system_blocks = [{"text": m["content"]} for m in messages if m.get("role") == "system" and m.get("content")]
    conversation = [
        {"role": m["role"], "content": [{"text": m["content"]}]}
        for m in messages
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]
    client = _get_bedrock_client(region)
    response = client.converse(
        modelId=model_id,
        system=system_blocks,
        messages=conversation,
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature, "topP": 0.9},
    )
    blocks = response.get("output", {}).get("message", {}).get("content", [])
    return "".join(
        b.get("text", "") for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str)
    ).strip()


def seed_default_tags() -> int:
    """Idempotently ensure the curated starter taxonomy exists in PostgreSQL."""
    from .models import Tag

    created_total = 0
    for slug, label, category, description in SEED_TAGS:
        _, created = Tag.objects.get_or_create(
            slug=slug,
            defaults={
                "label": label,
                "category": category,
                "description": description,
                "is_active": True,
            },
        )
        if created:
            created_total += 1
    return created_total


def classify_persona_tags_with_bedrock(
    name: str = "",
    tagline: str = "",
    memory_prompt: str = "",
    greeting: str = "",
    active_tags: list[dict] | None = None,
    llm_fn=None,
) -> dict | None:
    """
    Classify a persona against the active Tag whitelist in ONE Bedrock Converse call.
    Returns:
      - {"tags": [slug, ...], "suggested_tags": [slug, ...]} on success (empty lists if sparse)
      - None on transient Bedrock error/throttling (so callers preserve existing tags)
    """
    clean_memory = (memory_prompt or "").strip()
    clean_greeting = (greeting or "").strip()
    clean_tagline = (tagline or "").strip()

    # Guard sparse/empty personas (same lesson as initial_conflict_stage dry-run)
    if not clean_memory and not clean_greeting:
        return {"tags": [], "suggested_tags": []}

    if active_tags is None:
        from .models import Tag
        active_tags = [
            {"slug": t.slug, "label": t.label, "description": t.description}
            for t in Tag.objects.filter(is_active=True).order_by("slug")
        ]

    if not active_tags:
        return {"tags": [], "suggested_tags": []}

    allowed_slugs = {t["slug"] for t in active_tags}
    whitelist_lines = "\n".join(
        f"- {t['slug']}: {t.get('description') or t['label']}"
        for t in active_tags
    )

    user_parts = []
    if name and name.strip():
        user_parts.append(f"Name: {name.strip()[:80]}")
    if clean_tagline:
        user_parts.append(f"Tagline: {clean_tagline[:255]}")
    if clean_memory:
        user_parts.append(f"Backstory: {clean_memory[:1800]}")
    if clean_greeting:
        user_parts.append(f"Opening message: {clean_greeting[:1000]}")
    user_parts.append("Respond ONLY with valid JSON:")

    prompt = [
        {
            "role": "system",
            "content": (
                "You tag AI character roleplay personas for user discovery.\n"
                "Choose 1 to 4 tags STRICTLY from this allowed slug list:\n"
                f"{whitelist_lines}\n\n"
                "Output STRICT JSON with exactly two keys:\n"
                '{"tags": ["slug-1", "slug-2"], "suggested_tags": []}\n\n'
                "Rules:\n"
                "- Put the single BEST defining tag first in `tags` (max 4). Every slug in `tags` MUST come from the allowed list.\n"
                "- `suggested_tags`: 0 to 2 short lowercase hyphenated slugs ONLY if a major trope is genuinely missing "
                "from the allowed list (e.g. 'vampire', 'single-dad', 'bodyguard'). Otherwise leave `[]`.\n"
                "- Never invent character names, generic words ('ai', 'roleplay', 'chat', 'spicy', 'nsfw', 'man', 'woman'), "
                "or adjectives that already match an allowed tag.\n"
                "- Only tag 'husband'/'wife'/'boyfriend'/'girlfriend'/'ex-partner' if the text explicitly states that role.\n"
                "- Only tag 'enemies-to-lovers' if they genuinely start antagonistic/hostile; brooding-but-soft characters fit 'cold-softy'.\n"
                "- Output ONLY the JSON object, nothing else."
            ),
        },
        {
            "role": "user",
            "content": "\n".join(user_parts),
        },
    ]

    if llm_fn is None:
        llm_fn = _call_bedrock_tag_llm

    try:
        raw = llm_fn(prompt, max_tokens=140, temperature=0.1) or ""
    except Exception as exc:
        logger.warning("Bedrock persona tagging failed for %r: %s", name, exc)
        return None

    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        logger.warning("Tag classifier returned non-JSON for %r: %r", name, raw[:140])
        return None

    try:
        parsed = json.loads(raw[start : end + 1])
    except Exception:
        logger.warning("Tag classifier returned invalid JSON for %r: %r", name, raw[:140])
        return None

    raw_selected = parsed.get("tags") if isinstance(parsed.get("tags"), list) else []
    raw_suggested = parsed.get("suggested_tags") if isinstance(parsed.get("suggested_tags"), list) else []

    valid_tags: list[str] = []
    for item in raw_selected:
        if not isinstance(item, str):
            continue
        slug = slugify_tag(item)
        if slug in allowed_slugs and slug not in valid_tags:
            valid_tags.append(slug)
        if len(valid_tags) >= MAX_AUTO_TAGS:
            break

    clean_suggested: list[str] = []
    for item in raw_suggested:
        if not isinstance(item, str):
            continue
        slug = slugify_tag(item)
        if (
            not slug
            or slug in allowed_slugs
            or slug in _STOP_KEYWORDS
            or slug in valid_tags
            or slug in clean_suggested
            or len(slug) < 3
            or len(slug) > 32
        ):
            continue
        if len(slug.split("-")) > 3:
            continue
        clean_suggested.append(slug)
        if len(clean_suggested) >= MAX_SUGGESTED_TAGS:
            break

    return {"tags": valid_tags, "suggested_tags": clean_suggested}


def assign_tags_to_persona(
    persona,
    active_tags: list[dict] | None = None,
    llm_fn=None,
    dry_run: bool = False,
) -> dict:
    """
    Classify and save auto-generated PersonaTag rows for a persona.
    - Preserves any `source="manual"` PersonaTag overrides.
    - Stores `suggested_tags` silently as `Tag(is_active=False)` candidates and in `persona.search_keywords`.
    - Returns summary dict including status ("updated" | "skipped_empty" | "transient_error").
    """
    from .models import PersonaTag, Tag

    result = classify_persona_tags_with_bedrock(
        name=persona.name or "",
        tagline=persona.tagline or "",
        memory_prompt=persona.memory_prompt or "",
        greeting=persona.greeting or "",
        active_tags=active_tags,
        llm_fn=llm_fn,
    )
    if result is None:
        return {"status": "transient_error", "tags": [], "suggested_tags": []}

    selected_slugs = result["tags"]
    suggested_slugs = result["suggested_tags"]

    if not selected_slugs and not suggested_slugs and not (persona.memory_prompt or "").strip() and not (persona.greeting or "").strip():
        return {"status": "skipped_empty", "tags": [], "suggested_tags": []}

    if dry_run:
        return {
            "status": "dry_run",
            "tags": selected_slugs,
            "suggested_tags": suggested_slugs,
        }

    with transaction.atomic():
        # Preserve manually curated tags untouched
        manual_tag_ids = set(
            PersonaTag.objects.filter(persona=persona, source="manual").values_list("tag_id", flat=True)
        )
        has_manual_primary = PersonaTag.objects.filter(
            persona=persona, source="manual", is_primary=True
        ).exists()

        # Replace only auto-assigned tags
        PersonaTag.objects.filter(persona=persona, source="auto").delete()

        tag_map = {t.slug: t for t in Tag.objects.filter(slug__in=selected_slugs, is_active=True)}
        auto_created_primary = False
        for slug in selected_slugs:
            tag_obj = tag_map.get(slug)
            if not tag_obj or tag_obj.id in manual_tag_ids:
                continue
            is_primary = not has_manual_primary and not auto_created_primary
            PersonaTag.objects.create(
                persona=persona,
                tag=tag_obj,
                source="auto",
                is_primary=is_primary,
            )
            if is_primary:
                auto_created_primary = True

        # Store hidden emerging candidates (never auto-published)
        for sug_slug in suggested_slugs:
            try:
                tag_obj, created = Tag.objects.get_or_create(
                    slug=sug_slug,
                    defaults={
                        "label": _humanize_slug(sug_slug),
                        "category": "trope",
                        "description": "",
                        "is_active": False,
                        "suggestion_count": 1,
                    },
                )
                if not created and not tag_obj.is_active:
                    Tag.objects.filter(id=tag_obj.id).update(suggestion_count=F("suggestion_count") + 1)
            except IntegrityError:
                pass

        # Save hidden search keywords (suggested slugs only; active tags are already relational)
        if suggested_slugs != (persona.search_keywords or []):
            persona.search_keywords = suggested_slugs
            persona.save(update_fields=["search_keywords"])

    return {
        "status": "updated",
        "tags": selected_slugs,
        "suggested_tags": suggested_slugs,
    }
