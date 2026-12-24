import logging
import uuid

logger = logging.getLogger("amour.llm_observability")


def _read_int(values: dict, *keys: str) -> int | None:
    for key in keys:
        value = values.get(key)
        if value is not None:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                continue
    return None


def _resolve_attribution(
    user_id: str | None,
    persona_id: str | None,
    persona_name: str | None,
) -> dict:
    clean_user_id = str(user_id or "").strip()[:128]
    clean_persona_id = str(persona_id or "").strip()[:128]
    clean_persona_name = str(persona_name or "").strip()[:120]

    resolved_user_id = None
    if clean_user_id and clean_user_id.lower() != "guest":
        try:
            from django.contrib.auth import get_user_model

            User = get_user_model()
            if User.objects.filter(id=clean_user_id).exists():
                resolved_user_id = clean_user_id
        except Exception:
            resolved_user_id = None

    resolved_persona_id = None
    if clean_persona_id:
        try:
            parsed_uuid = uuid.UUID(clean_persona_id)
            from memory.models import Persona

            row = Persona.objects.filter(id=parsed_uuid).values_list("id", "name").first()
            if row:
                resolved_persona_id = row[0]
                if not clean_persona_name and row[1]:
                    clean_persona_name = str(row[1]).strip()[:120]
        except (ValueError, TypeError):
            resolved_persona_id = None
        except Exception:
            resolved_persona_id = None

    return {
        "user_id": resolved_user_id,
        "user_identifier": clean_user_id,
        "persona_id": resolved_persona_id,
        "persona_identifier": clean_persona_id,
        "persona_name": clean_persona_name,
    }


def extract_token_usage(usage: dict | None) -> tuple[int | None, int | None]:
    """Normalize Bedrock and OpenAI-compatible usage metadata."""
    if not isinstance(usage, dict):
        return None, None
    input_tokens = _read_int(usage, "inputTokens", "prompt_tokens", "input_tokens")
    output_tokens = _read_int(usage, "outputTokens", "completion_tokens", "output_tokens")
    return input_tokens, output_tokens


def extract_rate_limit_headers(headers) -> dict:
    """Read common OpenAI-compatible quota headers without storing provider credentials."""
    normalized = {str(key).lower(): value for key, value in (headers or {}).items()}
    return {
        "rate_limit_limit_requests": _read_int(normalized, "x-ratelimit-limit-requests"),
        "rate_limit_remaining_requests": _read_int(normalized, "x-ratelimit-remaining-requests"),
        "rate_limit_reset_requests": str(normalized.get("x-ratelimit-reset-requests", ""))[:64],
        "rate_limit_limit_tokens": _read_int(normalized, "x-ratelimit-limit-tokens"),
        "rate_limit_remaining_tokens": _read_int(normalized, "x-ratelimit-remaining-tokens"),
        "rate_limit_reset_tokens": str(normalized.get("x-ratelimit-reset-tokens", ""))[:64],
    }


def record_llm_request(
    *,
    provider: str,
    model: str,
    purpose: str = "chat",
    status: str,
    duration_ms: int,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    response_status: int | None = None,
    error_type: str = "",
    rate_limit_headers=None,
    user_id: str | None = None,
    persona_id: str | None = None,
    persona_name: str | None = None,
) -> None:
    """Persist metadata and user/persona attribution only; prompts and completions are never recorded."""
    try:
        from .models import LLMRequestMetric

        attribution = _resolve_attribution(user_id, persona_id, persona_name)
        LLMRequestMetric.objects.create(
            provider=provider[:32],
            model=model[:255],
            purpose=purpose[:32],
            status=status,
            duration_ms=max(0, duration_ms),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_status=response_status,
            error_type=error_type[:128],
            **attribution,
            **extract_rate_limit_headers(rate_limit_headers),
        )
    except Exception:
        logger.exception("Could not persist LLM request telemetry for provider %s", provider)
