"""
Main Response Generator Service.

Streamlined, single-prompt AI persona roleplay engine powered by Reeve memory graph
and Amazon Bedrock (Mistral Large v1) / Groq / OpenAI-compatible LLMs.
Directly generates immersive character responses with rich body language,
atmosphere, initiative, and conversational momentum.
"""

import logging
import re

from memory.reeve_service import (
    store_memory_for_user,
    retrieve_context_for_user,
    deduplicate_context,
)

from .prompt_builder import build_roleplay_system_prompt
from .llm_client import call_llm
from .sanitizer import sanitize_companion_reply
from .tone_tracker import classify_tone_and_conflict_with_bedrock

logger = logging.getLogger("amour.response_generator")

MIN_NAME_COOLDOWN_TURNS = 4
MAX_SHORT_TERM_HISTORY = 10
MAX_MEMORY_CONTEXT_CHARS = 2000
MAX_HISTORY_CHARS = 6500
MIN_RECENT_HISTORY_TURNS = 4
MAX_SINGLE_HISTORY_TURN_CHARS = 1500

AUTONOMOUS_NEXT_BEAT_CUE = (
    "[Advance the scene immediately with a bold new action and fresh dialogue—take full narrative lead and never repeat earlier lines.]"
)
AUTONOMOUS_RETRY_BEAT_CUE = (
    "[Output ONLY fresh new lines advancing the scene from here—never reuse, merge, or paraphrase anything from your earlier messages.]"
)

_AUTONOMOUS_LEAK_PATTERN = re.compile(
    r"\b(?:"
    r"you(?:'re|\s+are|\s+were)?\s+(?:so\s+|still\s+|completely\s+|being\s+)?(?:silent|quiet|speechless|mute)|"
    r"(?:you|u)\s+(?:are\s+not|aren't|ain't|not)\s+(?:speaking|talking|saying\s+anything|answering|replying|responding)|"
    r"not\s+speaking\s+anything|aren't\s+speaking|"
    r"(?:your|that)\s+silence|"
    r"why\s+(?:are\s+you|you're|aren't\s+you|won't\s+you)\s+(?:so\s+)?(?:silent|quiet|speaking|talking|saying\s+anything|answering|replying|responding)|"
    r"cat\s+got\s+your\s+tongue|silent\s+treatment|"
    r"(?:i\s+)?(?:don'?t|do\s+not|won'?t|will\s+not|cannot|can'?t|never|refuse\s+to)\s+wait\s+for\s+(?:an?\s+)?(?:answer|answers|reply|replies|response|responses)|"
    r"(?:not\s+going\s+to|not\s+gonna)\s+wait\s+for\s+(?:an?\s+)?(?:answer|reply|response)"
    r")\b",
    re.IGNORECASE,
)

_LEGACY_META_USER_PREFIXES = (
    "[continue the scene",
    "[scene direction",
    "[next beat",
    "[follow-up beat",
    "[output only your brand-new",
    "[output only fresh new",
    "[advance the scene",
)


def _is_echoing_previous_reply(candidate: str, previous_assistant_turns: list[str]) -> bool:
    """Detect if an autonomous reply combines or copies phrases from recent assistant messages."""
    if not candidate or not previous_assistant_turns:
        return False

    cand_words = re.findall(r"[a-z0-9']+", candidate.lower())
    if not cand_words:
        return False
    cand_joined = " ".join(cand_words)

    ref_4grams: set[tuple[str, ...]] = set()
    for prev in previous_assistant_turns:
        prev_words = re.findall(r"[a-z0-9']+", prev.lower())
        if len(prev_words) >= 4 and cand_joined == " ".join(prev_words):
            return True
        for sentence in re.split(r"[.!?\n]+", prev):
            sent_words = re.findall(r"[a-z0-9']+", sentence.lower())
            if len(sent_words) >= 5 and " ".join(sent_words) in cand_joined:
                return True
        for idx in range(len(prev_words) - 3):
            ref_4grams.add(tuple(prev_words[idx : idx + 4]))

    if len(cand_words) >= 7 and ref_4grams:
        cand_4grams = [tuple(cand_words[idx : idx + 4]) for idx in range(len(cand_words) - 3)]
        overlap_ratio = sum(1 for gram in cand_4grams if gram in ref_4grams) / len(cand_4grams)
        if overlap_ratio >= 0.35:
            return True

    return False


def _scrub_rejected_variants_from_memory(memory_context: str, rejected_variants: list[str]) -> str:
    """Remove Reeve memory blocks that echo a rejected reply during regeneration."""
    if not memory_context or not rejected_variants:
        return memory_context

    kept_blocks = []
    for block in memory_context.split("\n\n"):
        clean_block = block.strip()
        if not clean_block:
            continue
        if "[PENDING" in clean_block:
            pending_parts = re.split(r"(?=\[PENDING\b)", clean_block)
            header = ""
            kept_pending = []
            for part in pending_parts:
                clean_part = part.strip()
                if not clean_part:
                    continue
                if not clean_part.startswith("[PENDING"):
                    header = clean_part
                elif not _is_echoing_previous_reply(clean_part, rejected_variants):
                    kept_pending.append(clean_part)
            if kept_pending:
                if header:
                    kept_blocks.append("\n".join([header, *kept_pending]))
                else:
                    kept_blocks.append("\n".join(kept_pending))
            continue
        if _is_echoing_previous_reply(clean_block, rejected_variants):
            continue
        kept_blocks.append(clean_block)
    return "\n\n".join(kept_blocks)


def _count_trailing_assistant_streak(conversation_history: list | None) -> int:
    """Count consecutive trailing assistant turns to rotate autonomous continuation beats."""
    streak = 0
    for turn in reversed(conversation_history or []):
        role = turn.get("role")
        content = turn.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if role == "assistant":
            streak += 1
        elif role == "user":
            if content.strip().lower().startswith(_LEGACY_META_USER_PREFIXES):
                continue
            break
    return streak


def _strip_silence_complaint_sentences(text: str) -> str:
    """Remove prior silence/waiting meta-sentences from assistant turns during autonomous continuation."""
    if not text or not _AUTONOMOUS_LEAK_PATTERN.search(text):
        return text

    kept_paragraphs = []
    for paragraph in text.splitlines():
        stripped_paragraph = paragraph.strip()
        if not stripped_paragraph:
            continue
        sentences = re.split(r"(?<=[.!?])\s+|(?<=[.!?][\"”'*])\s+", stripped_paragraph)
        kept_sentences = [s for s in sentences if s and not _AUTONOMOUS_LEAK_PATTERN.search(s)]
        if kept_sentences:
            kept_paragraphs.append(" ".join(kept_sentences))
    return "\n\n".join(kept_paragraphs)


def _cap_memory_context(context: str, max_chars: int = MAX_MEMORY_CONTEXT_CHARS) -> str:
    """Cap retrieved memory context cleanly by paragraph block, clamping an oversized first block."""
    clean = (context or "").strip()
    if not clean or len(clean) <= max_chars:
        return clean

    blocks = [b.strip() for b in clean.split("\n\n") if b.strip()]
    if not blocks:
        return clean[:max_chars].rstrip()

    kept = []
    total_len = 0
    for block in blocks:
        separator_len = 2 if kept else 0
        if total_len + separator_len + len(block) <= max_chars:
            kept.append(block)
            total_len += separator_len + len(block)
            continue

        if not kept:
            # Slice oversized first block at a clean boundary so top-priority memory isn't wiped out
            clipped = block[:max_chars]
            last_space = clipped.rfind(" ")
            if last_space > int(max_chars * 0.6):
                clipped = clipped[:last_space]
            kept.append(clipped.rstrip())
        break

    return "\n\n".join(kept)


def _trim_history_turns_to_budget(
    turns: list[tuple[str, str]],
    max_chars: int = MAX_HISTORY_CHARS,
    min_turns: int = MIN_RECENT_HISTORY_TURNS,
    max_single_turn_chars: int = MAX_SINGLE_HISTORY_TURN_CHARS,
) -> list[tuple[str, str]]:
    """Keep the newest turns within char budget while preserving at least `min_turns` recent turns."""
    if not turns:
        return []

    total_all = sum(len(c) for _, c in turns)
    if total_all <= max_chars:
        return turns

    selected_rev: list[tuple[str, str]] = []
    used_chars = 0
    for role, content in reversed(turns):
        adjusted = content
        if len(selected_rev) < min_turns:
            if used_chars + len(adjusted) > max_chars and len(adjusted) > max_single_turn_chars:
                adjusted = adjusted[-max_single_turn_chars:].lstrip()
            selected_rev.append((role, adjusted))
            used_chars += len(adjusted)
            continue

        if used_chars + len(adjusted) > max_chars:
            break
        selected_rev.append((role, adjusted))
        used_chars += len(adjusted)

    selected_rev.reverse()
    return selected_rev


def _build_conversation_messages(
    system_prompt: str,
    conversation_history: list,
    message: str,
    is_autonomous: bool,
    autonomous_cue: str = AUTONOMOUS_NEXT_BEAT_CUE,
) -> list[dict]:
    """Assemble LLM messages within history budget, merging same-role turns on autonomous continue."""
    cleaned_turns: list[tuple[str, str]] = []
    for turn in (conversation_history or [])[-MAX_SHORT_TERM_HISTORY:]:
        role = turn.get("role")
        content = turn.get("content")
        if role not in ("user", "assistant") or not content or not isinstance(content, str):
            continue
        clean_content = content.strip()
        if not clean_content:
            continue
        if is_autonomous:
            if role == "user" and clean_content.lower().startswith(_LEGACY_META_USER_PREFIXES):
                continue
            if role == "assistant":
                clean_content = _strip_silence_complaint_sentences(clean_content)
                if not clean_content:
                    continue
        cleaned_turns.append((role, clean_content))

    budgeted_turns = _trim_history_turns_to_budget(cleaned_turns)

    messages = [{"role": "system", "content": system_prompt}]
    for role, clean_content in budgeted_turns:
        if messages[-1]["role"] == role:
            messages[-1]["content"] += f"\n\n{clean_content}"
        else:
            messages.append({"role": role, "content": clean_content})

    if is_autonomous:
        messages.append({"role": "user", "content": autonomous_cue})
    else:
        messages.append({"role": "user", "content": message.strip()})
    return messages

NAME_INTENT_PATTERN = re.compile(
    r"\b("
    r"what('s| is) my name|"
    r"who am i|"
    r"do you (know|remember) my name|"
    r"what do you call me|"
    r"say my name|"
    r"tell me my name|"
    r"guess my name|"
    r"my name is what"
    r")\b",
    re.IGNORECASE,
)


def should_allow_name_in_turn(
    user_name: str,
    conversation_history: list = None,
    current_message: str = "",
    min_cooldown: int = MIN_NAME_COOLDOWN_TURNS,
) -> bool:
    """
    Cadence controller: enforces a minimum 4-turn cooldown between assistant replies that mention
    the user's name. Once outside cooldown (or if the user directly asks for their name/identity),
    returns True, allowing the LLM to decide naturally according to the prompt without artificial
    probability restrictions.
    """
    if not user_name:
        return False
    first_name = user_name.strip().split()[0]
    if not first_name or first_name.lower() in ("guest", "user", "anonymous"):
        return False

    # 1. Direct inquiry override: if user asks for their name or identity, always allow
    if current_message and NAME_INTENT_PATTERN.search(current_message):
        return True

    bot_turns = [
        turn.get("content", "")
        for turn in (conversation_history or [])
        if turn.get("role") == "assistant"
    ]
    name_pat = re.compile(rf"\b{re.escape(first_name)}\b", re.IGNORECASE)

    turns_since_mention = None
    for idx, content in enumerate(reversed(bot_turns)):
        if name_pat.search(content):
            turns_since_mention = idx
            break

    # 2. Mandatory Cooldown: if bot used name in last `min_cooldown` (4) assistant turns, disallow
    if turns_since_mention is not None and turns_since_mention < min_cooldown:
        return False

    # 3. Outside cooldown: allow the LLM to decide naturally
    return True


def generate_companion_reply(
    message: str,
    namespace: str,
    persona_name: str = "Companion",
    persona_age: int = None,
    persona_tagline: str = "",
    greeting: str = "",
    memory_prompt: str = "",
    client_time: str = None,
    client_timezone: str = None,
    user_name: str = "",
    conversation_history: list = None,
    current_conflict_stage: int = 0,
    started_in_conflict: bool = False,
    user_key: str = None,
    persist_exchange_to_memory: bool = True,
    reply_length: str = "default",
    is_autonomous_continue: bool = False,
    story_tone: str = "default",
    is_regenerate: bool = False,
    rejected_variants: list[str] | None = None,
    regenerate_direction: str = "",
    response_style: str = "unspecified",
    custom_style_instruction: str = "",
    metric_user_id: str | None = None,
    metric_persona_id: str | None = None,
    metric_persona_name: str | None = None,
) -> dict:
    """
    Single-prompt AI persona response generation.
    Retrieves Reeve memory, formats up to the last 10 messages from PostgreSQL,
    and calls the LLM directly for rich, forward-moving roleplay.
    Supports autonomous continue when the user remains silent or prompts the bot to take the lead.
    """
    user_clean_name = user_name.strip() if user_name else ""
    allow_name = should_allow_name_in_turn(
        user_clean_name,
        conversation_history,
        current_message=message,
    )

    clean_msg = (message or "").strip()
    is_autonomous = bool(is_autonomous_continue or not clean_msg)

    # 1. Retrieve historical memory context from Reeve
    memory_query = clean_msg
    if not memory_query:
        memory_query = (conversation_history[-1].get("content") if conversation_history else greeting) or "conversation"

    try:
        raw_memory_context = retrieve_context_for_user(
            memory_query,
            namespace,
            user_key=user_key,
        ) or ""
        memory_context = deduplicate_context(str(raw_memory_context))
    except Exception as exc:
        logger.warning("Error retrieving memory context from Reeve: %s", exc)
        memory_context = ""

    if memory_context:
        # Scrub internal engine brand names and legacy autonomous labels so the persona never picks up on them
        memory_context = re.sub(r"\bReeve\b", "memory", memory_context, flags=re.IGNORECASE)
        memory_context = re.sub(r"\bAssistant\s*\(continued\):", "Assistant:", memory_context, flags=re.IGNORECASE)
        if is_autonomous:
            memory_context = _strip_silence_complaint_sentences(memory_context)
        if is_regenerate and rejected_variants:
            memory_context = _scrub_rejected_variants_from_memory(memory_context, rejected_variants)
        memory_context = _cap_memory_context(memory_context)

    # 2. Build the single comprehensive roleplay system prompt
    clean_tone = (story_tone or "default").strip().lower()
    if clean_tone not in {"default", "casual", "comfort", "mature"}:
        clean_tone = "default"

    # Pure LLM-driven tone & conflict classification via Bedrock (no hardcoded regex)
    last_assistant_msg = next(
        (
            turn["content"]
            for turn in reversed(conversation_history or [])
            if turn.get("role") == "assistant" and isinstance(turn.get("content"), str)
        ),
        "",
    )
    next_conflict_stage = max(0, min(2, int(current_conflict_stage or 0)))
    if clean_msg and not is_autonomous and not is_regenerate:
        clean_tone, next_conflict_stage = classify_tone_and_conflict_with_bedrock(
            user_message=clean_msg,
            current_tone=clean_tone,
            current_conflict_stage=next_conflict_stage,
            last_assistant_message=last_assistant_msg,
        )

    autonomous_streak = _count_trailing_assistant_streak(conversation_history) if is_autonomous else 0
    clean_direction = " ".join((regenerate_direction or "").split())[:240] if is_regenerate else ""
    clean_style = (response_style or "unspecified").strip().lower()
    if clean_style not in {"unspecified", "roleplay", "romance", "casual", "flirty", "snappy", "custom"}:
        clean_style = "unspecified"
    if clean_style == "custom" and not (custom_style_instruction or "").strip():
        clean_style = "unspecified"

    system_prompt = build_roleplay_system_prompt(
        persona_name=persona_name,
        persona_age=persona_age,
        persona_tagline=persona_tagline,
        greeting=greeting,
        memory_prompt=memory_prompt,
        user_name=user_clean_name,
        client_time=client_time,
        client_timezone=client_timezone,
        memory_context=memory_context,
        current_message=clean_msg,
        has_history=bool(conversation_history),
        allow_user_name=allow_name,
        reply_length=reply_length,
        is_autonomous_continue=is_autonomous,
        story_tone=clean_tone,
        is_regenerate=is_regenerate,
        rejected_variants=rejected_variants,
        autonomous_streak=autonomous_streak,
        conflict_stage=next_conflict_stage,
        started_in_conflict=started_in_conflict,
        regenerate_direction=clean_direction,
        response_style=clean_style,
        custom_style_instruction=custom_style_instruction,
    )

    # 3 & 4. Direct LLM call with fallback model chain & TPM-safe token runways
    clean_length = (reply_length or "default").strip().lower()
    if clean_length == "short":
        # 512 tokens keeps 1-2 sentences safe from truncation while cutting upfront TPM reserve
        target_max_tokens = 512
    elif clean_length == "long":
        # 1536 tokens (~3.8x observed 398-token average) allows 3-4 rich paragraphs without blowing 8K TPM
        target_max_tokens = 1536
    else:
        # 1024 tokens (~2.5x observed average output) avoids over-reserving Groq TPM upfront
        target_max_tokens = 1024

    if clean_style in ("casual", "snappy"):
        target_max_tokens = min(target_max_tokens, 360)
    elif clean_style == "roleplay":
        target_max_tokens = max(target_max_tokens, 768)

    if is_regenerate and clean_direction:
        target_max_tokens = max(target_max_tokens, 1024)

    recent_assistant_texts = [
        turn["content"].strip()
        for turn in (conversation_history or [])[-MAX_SHORT_TERM_HISTORY:]
        if turn.get("role") == "assistant" and isinstance(turn.get("content"), str) and turn["content"].strip()
    ][-3:]

    clean_rejected = [v.strip() for v in (rejected_variants or []) if isinstance(v, str) and v.strip()]
    if is_autonomous:
        cues_to_try = [AUTONOMOUS_NEXT_BEAT_CUE, AUTONOMOUS_RETRY_BEAT_CUE]
    elif is_regenerate:
        cues_to_try = [None, None]  # allow 1 retry if regenerated draft still clones a rejected variant
    else:
        cues_to_try = [None]

    reply = ""
    successful_model = None
    retry_rejected = list(clean_rejected)

    for attempt_idx, cue in enumerate(cues_to_try):
        attempt_system_prompt = system_prompt
        if is_regenerate and attempt_idx > 0 and retry_rejected != clean_rejected:
            attempt_system_prompt = build_roleplay_system_prompt(
                persona_name=persona_name,
                persona_age=persona_age,
                persona_tagline=persona_tagline,
                greeting=greeting,
                memory_prompt=memory_prompt,
                user_name=user_clean_name,
                client_time=client_time,
                client_timezone=client_timezone,
                memory_context=memory_context,
                current_message=clean_msg,
                has_history=bool(conversation_history),
                allow_user_name=allow_name,
                reply_length=reply_length,
                is_autonomous_continue=is_autonomous,
                story_tone=clean_tone,
                is_regenerate=is_regenerate,
                rejected_variants=retry_rejected,
                autonomous_streak=autonomous_streak,
                conflict_stage=next_conflict_stage,
                started_in_conflict=started_in_conflict,
                regenerate_direction=clean_direction,
                response_style=clean_style,
                custom_style_instruction=custom_style_instruction,
            )

        messages = _build_conversation_messages(
            system_prompt=attempt_system_prompt,
            conversation_history=conversation_history,
            message=clean_msg,
            is_autonomous=is_autonomous,
            autonomous_cue=cue or AUTONOMOUS_NEXT_BEAT_CUE,
        )
        if is_regenerate and clean_direction:
            temp = 0.88 if attempt_idx == 0 else 0.95
            freq_pen = 0.35 if attempt_idx == 0 else 0.5
            pres_pen = 0.4 if attempt_idx == 0 else 0.55
        elif is_regenerate:
            temp = 1.0 if attempt_idx == 0 else 1.08
            freq_pen = 0.45 if attempt_idx == 0 else 0.65
            pres_pen = 0.6 if attempt_idx == 0 else 0.75
        elif is_autonomous:
            temp = 0.92 if attempt_idx == 0 else 0.85
            freq_pen = 0.45 if attempt_idx == 0 else 0.6
            pres_pen = 0.5 if attempt_idx == 0 else 0.6
        else:
            temp = 0.88
            freq_pen = 0.25
            pres_pen = 0.25

        metric_purpose = (
            "regenerate"
            if is_regenerate
            else ("continue" if is_autonomous else "chat")
        )
        raw_text, attempt_model = call_llm(
            messages=messages,
            max_tokens=target_max_tokens,
            temperature=temp,
            frequency_penalty=freq_pen,
            presence_penalty=pres_pen,
            purpose=metric_purpose,
            user_id=metric_user_id,
            persona_id=metric_persona_id,
            persona_name=metric_persona_name or persona_name,
        )
        if not raw_text:
            break

        # 5. Sanitize reply (zero emojis, remove accidental code blocks, clean name vocatives)
        candidate_reply = sanitize_companion_reply(
            raw_text,
            user_name=user_clean_name,
            allow_name=allow_name,
        )
        reply = candidate_reply
        successful_model = attempt_model

        has_silence_leak = is_autonomous and bool(_AUTONOMOUS_LEAK_PATTERN.search(candidate_reply))
        echo_targets = (recent_assistant_texts if is_autonomous else []) + (retry_rejected if is_regenerate else [])
        has_echo_leak = bool(echo_targets) and _is_echoing_previous_reply(candidate_reply, echo_targets)

        if not has_silence_leak and not has_echo_leak:
            break
        if is_regenerate and has_echo_leak and candidate_reply:
            retry_rejected.append(candidate_reply)
        logger.info(
            "Reply triggered retry guard (autonomous=%s, regenerate=%s, silence_leak=%s, echo_leak=%s).",
            is_autonomous,
            is_regenerate,
            has_silence_leak,
            has_echo_leak,
        )

    if not reply:
        logger.error("Failed to generate companion reply from all configured models.")
        return {
            "success": False,
            "error": {"code": "COMPANION_GENERATION_FAILED", "message": "All LLM models failed."},
            "reply": "",
            "namespace": namespace,
        }

    # 6. Optionally persist exchange to Reeve
    if reply and persist_exchange_to_memory:
        try:
            exchange_text = (
                f"User: {clean_msg}\nAssistant: {reply}"
                if clean_msg and not is_autonomous_continue
                else f"Assistant: {reply}"
            )
            store_memory_for_user(
                exchange_text,
                namespace,
                user_key=user_key,
            )
        except Exception as exc:
            logger.warning("Failed to store exchange in Reeve: %s", exc)

    return {
        "success": True,
        "reply": reply,
        "conflict_stage": next_conflict_stage,
        "story_tone": clean_tone,
        "response_style": clean_style,
        "context": memory_context,
        "namespace": namespace,
        "model": successful_model,
    }
