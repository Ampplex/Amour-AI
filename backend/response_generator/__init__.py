"""
Response Generator package for Closi AI.

Modular conversational persona response generation, KV cache prompt assembly,
output sanitization, tone tracking, and LLM inference.
"""

from .generator import generate_companion_reply
from .prompt_builder import (
    build_roleplay_system_prompt,
    get_bucketed_time_str,
)
from .llm_client import (
    call_llm,
    get_llm_configuration,
)
from .sanitizer import (
    sanitize_companion_reply,
    strip_emojis,
    clean_user_name_vocatives,
)
from .tone_tracker import (
    classify_tone_with_bedrock,
    classify_tone_and_conflict_with_bedrock,
    classify_initial_conflict_stage_with_bedrock,
    VALID_TONES,
)
from .response_styles import (
    RESPONSE_STYLE_PRESETS,
    VALID_RESPONSE_STYLE_SLUGS,
    get_response_style_directive,
    list_response_style_presets,
    sanitize_style_instruction,
)

__all__ = [
    "generate_companion_reply",
    "build_roleplay_system_prompt",
    "get_bucketed_time_str",
    "call_llm",
    "get_llm_configuration",
    "sanitize_companion_reply",
    "strip_emojis",
    "clean_user_name_vocatives",
    "classify_tone_with_bedrock",
    "classify_tone_and_conflict_with_bedrock",
    "classify_initial_conflict_stage_with_bedrock",
    "VALID_TONES",
    "RESPONSE_STYLE_PRESETS",
    "VALID_RESPONSE_STYLE_SLUGS",
    "get_response_style_directive",
    "list_response_style_presets",
    "sanitize_style_instruction",
]
