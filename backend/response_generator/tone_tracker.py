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
