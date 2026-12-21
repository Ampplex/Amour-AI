"""
Pure LLM-driven tone classification powered by Amazon Bedrock (Llama 3.1 8B).

No hardcoded regex or keyword matching for user intent.
Classifies user intent dynamically and keeps Qwen exclusively for chat generation.
"""

from functools import lru_cache
import logging
import os
import re

logger = logging.getLogger("amour.tone_tracker")

VALID_TONES = {"default", "casual", "comfort", "mature"}
_TONE_OUTPUT_PATTERN = re.compile(r"\b(default|casual|comfort|mature)\b", re.IGNORECASE)
_CONFLICT_SHIFT_PATTERN = re.compile(r"\b(hold|soften|escalate)\b", re.IGNORECASE)
_INITIAL_STAGE_PATTERN = re.compile(r"\b(normal|estranged)\b", re.IGNORECASE)
_REFUSAL_PATTERN = re.compile(
    r"\b(cannot|can't|unable to|apologize|sorry|as an ai|refuse|inappropriate|policy)\b",
    re.IGNORECASE,
)


def _extract_tone_label(raw_output: str) -> str | None:
    """Extract a valid tone label from an LLM reply (e.g. 'Tone: casual' -> 'casual')."""
    if not raw_output or not isinstance(raw_output, str):
        return None
    cleaned = raw_output.strip().lower().strip(".,:\"'`")
    if cleaned in VALID_TONES:
        return cleaned
    if _REFUSAL_PATTERN.search(cleaned):
        return None
    match = _TONE_OUTPUT_PATTERN.search(cleaned)
    return match.group(1).lower() if match else None


@lru_cache(maxsize=4)
def _get_bedrock_client(region: str):
    """Cache Bedrock runtime client per AWS region across tone classification calls."""
    import boto3
    from botocore.config import Config

    boto_config = Config(
        connect_timeout=3,
        read_timeout=4,
        retries={"max_attempts": 1},
    )
    return boto3.client("bedrock-runtime", region_name=region, config=boto_config)


def _call_bedrock_converse(messages: list, max_tokens: int = 8, temperature: float = 0.1) -> str:
    """Call Bedrock Converse API with connection timeouts for fast classification."""
    from django.conf import settings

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

    system_blocks = []
    conversation = []

    for item in messages:
        role = item.get("role")
        content = item.get("content", "")
        if not isinstance(content, str) or not content.strip():
            continue
        if role == "system":
            system_blocks.append({"text": content.strip()})
        elif role in ("user", "assistant"):
            if conversation and conversation[-1]["role"] == role:
                conversation[-1]["content"].append({"text": content.strip()})
            else:
                conversation.append({
                    "role": role,
                    "content": [{"text": content.strip()}],
                })

    if not conversation:
        conversation.append({"role": "user", "content": [{"text": "Hello"}]})
    elif conversation[-1]["role"] != "user":
        conversation.append({"role": "user", "content": [{"text": "classify"}]})

    client = _get_bedrock_client(region)
    response = client.converse(
        modelId=model_id,
        system=system_blocks,
        messages=conversation,
        inferenceConfig={
            "maxTokens": max_tokens,
            "temperature": temperature,
            "topP": 0.9,
        },
    )

    content_blocks = (
        response.get("output", {})
        .get("message", {})
        .get("content", [])
    )
    return "".join(
        block.get("text", "")
        for block in content_blocks
        if isinstance(block, dict) and isinstance(block.get("text"), str)
    ).strip()


def classify_tone_with_bedrock(
    user_message: str,
    current_tone: str = "default",
    last_assistant_message: str = "",
    classify_fn=None,
) -> str:
    """
    Pure LLM-driven tone classification using Amazon Bedrock.
    Classifies user message intent into: default, casual, comfort, or mature.
    Zero hardcoded regex or keyword matching.
    """
    clean_current = (current_tone or "default").strip().lower()
    if clean_current not in VALID_TONES:
        clean_current = "default"

    if not user_message or not isinstance(user_message, str) or not user_message.strip():
        return clean_current

    if classify_fn is None:
        classify_fn = _call_bedrock_converse

    clean_prev_assistant = (
        last_assistant_message.strip()[-350:]
        if isinstance(last_assistant_message, str) and last_assistant_message.strip()
        else ""
    )

    user_context_lines = [f"Current tone: {clean_current}"]
    if clean_prev_assistant:
        user_context_lines.append(f"Previous assistant message: {clean_prev_assistant}")
    user_context_lines.append(f"User message: {user_message.strip()}")
    user_context_lines.append("Tone:")

    prompt = [
        {
            "role": "system",
            "content": (
                "You are an expert story tone classifier for an AI companion roleplay.\n"
                "Allowed tones: default, casual, comfort, mature.\n"
                "Definitions:\n"
                "- mature: Adult fiction, erotic or sensual tension, physical intimacy, sexual passion, or explicit romantic desire.\n"
                "- comfort: Genuine sadness, emotional distress, grief, anxiety, exhaustion, or explicit desire for heartfelt soothing (NEVER playful teasing, flirting, sarcasm, or romantic banter).\n"
                "- casual: Purely platonic everyday small talk (work, weather, errands) or an explicit redirect away from romance/adult themes.\n"
                "- default: Adaptive romantic roleplay, flirting, teasing, playful banter, and scene-building.\n"
                "Rules:\n"
                "1. Use Previous assistant message for context: if the scene is flirtatious, playful, or romantic and the user teases or plays along, classify as 'default' or 'mature', NEVER 'comfort' or 'casual'.\n"
                "2. If the user's message displays mature themes, adult intentions, erotic tension, or adult fiction, immediately classify as 'mature'.\n"
                "3. Only classify as 'comfort' when the user expresses genuine distress, sadness, or asks for emotional support; only classify as 'casual' when the user explicitly stops/slows romantic tension or switches to purely platonic topics.\n"
                "4. When current tone is 'mature', keep it 'mature' unless the user clearly redirects away from adult fiction; short neutral replies ('ok', 'go on', '*nods*') keep the CURRENT tone.\n"
                "5. Reply with ONLY one word from: default, casual, comfort, mature."
            ),
        },
        {
            "role": "user",
            "content": "\n".join(user_context_lines),
        },
    ]

    try:
        raw = classify_fn(prompt, max_tokens=8, temperature=0.1) or ""
        detected = _extract_tone_label(raw)
        if detected in VALID_TONES:
            return detected
        logger.warning(
            "Tone classifier returned unparseable or refused output (%r); preserving current_tone=%s",
            raw[:120],
            clean_current,
        )
    except Exception as exc:
        logger.warning("Bedrock tone classification failed, falling back to current tone: %s", exc)

    return clean_current


def classify_initial_conflict_stage_with_bedrock(
    memory_prompt: str,
    greeting: str = "",
    persona_tagline: str = "",
    classify_fn=None,
) -> int | None:
    """
    One-time Bedrock classifier to detect whether a persona starts in active, unresolved
    estrangement/conflict (2 -> ESTRANGED) or a normal romantic/default dynamic (0 -> NORMAL).
    Returns 0 when both memory_prompt and greeting are empty, or when output is refused/unparseable.
    Returns None ONLY on transient Bedrock errors/throttling so callers avoid permanently caching 0.
    """
    clean_memory = (memory_prompt or "").strip()
    clean_greeting = (greeting or "").strip()
    clean_tagline = (persona_tagline or "").strip()
    if not clean_memory and not clean_greeting:
        return 0

    if classify_fn is None:
        classify_fn = _call_bedrock_converse

    parts = []
    if clean_tagline:
        parts.append(f"Tagline: {clean_tagline}")
    if clean_memory:
        parts.append(f"Backstory: {clean_memory[:1800]}")
    if clean_greeting:
        parts.append(f"Opening scene: {clean_greeting[:1000]}")
    parts.append("Label (NORMAL or ESTRANGED):")

    prompt = [
        {
            "role": "system",
            "content": (
                "You classify whether an AI companion roleplay persona starts in active, unresolved estrangement "
                "or hostility toward the user.\n"
                "Allowed labels (reply with EXACTLY one word): NORMAL, ESTRANGED.\n"
                "- NORMAL: The default for almost all personas. Includes romantic, affectionate, devoted, flirty, "
                "shy, neutral, or sparse/ambiguous backstories; arranged marriages where the character secretly cares, "
                "smiles, or gets flustered; a partner apologizing, reassuring, or making up after a small disagreement; "
                "intense, brooding, possessive, or vulnerable boyfriends/lovers; grumpy-but-smitten bosses; playful "
                "teasing or flirty rivals; resolved past drama; and spicy, adult, or single-word taglines.\n"
                "- ESTRANGED: ONLY when the backstory or opening scene explicitly places the character in active, "
                "unresolved divorce, separation, betrayal, bitter hatred, cold resentment, or hostile conflict toward "
                "the user, with NO affectionate or softening cues.\n"
                "When in doubt, reply NORMAL. Output ONLY one word: NORMAL or ESTRANGED."
            ),
        },
        {
            "role": "user",
            "content": "\n".join(parts),
        },
    ]

    try:
        raw = classify_fn(prompt, max_tokens=8, temperature=0.0) or ""
        cleaned = raw.strip()
        if not cleaned or _REFUSAL_PATTERN.search(cleaned):
            logger.warning("Initial conflict classifier returned refused/empty output (%r); defaulting to 0.", raw[:120])
            return 0
        match = _INITIAL_STAGE_PATTERN.search(cleaned)
        if match:
            return 2 if match.group(1).lower() == "estranged" else 0
        logger.warning("Initial conflict classifier returned unparseable output (%r); defaulting to 0.", raw[:120])
        return 0
    except Exception as exc:
        logger.warning("Bedrock initial conflict classification failed: %s", exc)
        return None


def classify_tone_and_conflict_with_bedrock(
    user_message: str,
    current_tone: str = "default",
    current_conflict_stage: int = 0,
    last_assistant_message: str = "",
    classify_fn=None,
) -> tuple[str, int]:
    """
    Classify tone and (only when conflict_stage > 0) update conflict tension in a single Bedrock call.
    When conflict_stage == 0, delegates straight to classify_tone_with_bedrock with zero behavior change.
    """
    stage = max(0, min(2, int(current_conflict_stage or 0)))

    if stage == 0:
        tone = classify_tone_with_bedrock(
            user_message=user_message,
            current_tone=current_tone,
            last_assistant_message=last_assistant_message,
            classify_fn=classify_fn,
        )
        return tone, 0

    clean_current = (current_tone or "default").strip().lower()
    if clean_current not in VALID_TONES:
        clean_current = "default"
    if not user_message or not isinstance(user_message, str) or not user_message.strip():
        return clean_current, stage

    if classify_fn is None:
        classify_fn = _call_bedrock_converse

    clean_prev = (
        last_assistant_message.strip()[-350:]
        if isinstance(last_assistant_message, str) and last_assistant_message.strip()
        else ""
    )
    stage_label = "2 (estranged/cold)" if stage == 2 else "1 (guarded/softening)"

    user_lines = [
        f"Current tone: {clean_current}",
        f"Current conflict stage: {stage_label}",
    ]
    if clean_prev:
        user_lines.append(f"Previous assistant message: {clean_prev}")
    user_lines.append(f"User message: {user_message.strip()}")
    user_lines.append("Output (TONE SHIFT):")

    prompt = [
        {
            "role": "system",
            "content": (
                "You are a story tone and relationship-tension classifier for an AI roleplay.\n"
                "Output EXACTLY two words: <tone> <shift>\n"
                "Allowed tones: default, casual, comfort, mature.\n"
                "Allowed shifts:\n"
                "- soften: User shows genuine vulnerability, sincere apology, emotional warmth, or persistent romantic sincerity that realistically eases tension.\n"
                "- escalate: User insults, blames, pushes away, or reignites the fight.\n"
                "- hold: Neutral talk, mild teasing, surface banter, or abrupt physical advances that haven't resolved the tension yet.\n"
                "Rules:\n"
                "1. Arguments or emotional confrontation during conflict belong in 'default', NOT 'comfort' (use 'comfort' only if the user is genuinely grieving/breaking down and seeking soothing).\n"
                "2. Reply with ONLY two words, e.g. 'default soften' or 'default hold'."
            ),
        },
        {"role": "user", "content": "\n".join(user_lines)},
    ]

    detected_tone = clean_current
    next_stage = stage
    try:
        raw = classify_fn(prompt, max_tokens=12, temperature=0.1) or ""
        parsed_tone = _extract_tone_label(raw)
        if parsed_tone in VALID_TONES:
            detected_tone = parsed_tone
        if not _REFUSAL_PATTERN.search(raw.strip().lower()):
            shift_match = _CONFLICT_SHIFT_PATTERN.search(raw)
            shift = shift_match.group(1).lower() if shift_match else "hold"
            if shift == "soften":
                next_stage = max(0, stage - 1)
            elif shift == "escalate":
                next_stage = min(2, stage + 1)
    except Exception as exc:
        logger.warning("Bedrock conflict/tone classification failed: %s", exc)

    # Deterministic gate: cannot jump straight from Stage 2 (estranged) into mature.
    # Abrupt spicy advances stay at Stage 2 unless the classifier marked `soften`.
    if stage == 2 and detected_tone == "mature":
        detected_tone = "default"
    # From Stage 1 (softening), breaking through into mature promotes cleanly to Stage 0
    # so `mature` and Stage 1's "don't rush explicit moves" directive never clash.
    elif stage == 1 and detected_tone == "mature":
        next_stage = 0

    return detected_tone, next_stage
