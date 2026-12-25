import logging
import time
from django.db import transaction
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from .crypto import (
    encrypt_chat_message,
    decrypt_chat_message,
    migrate_user_messages_to_client_key,
)
from .reeve_service import (
    get_reeve_status,
    store_memory_for_user,
    query_memory_for_user,
    retrieve_context_for_user,
    clear_user_memories,
)
from response_generator import (
    generate_companion_reply,
    classify_initial_conflict_stage_with_bedrock,
    list_response_style_presets,
    sanitize_style_instruction,
    strip_emojis,
    VALID_RESPONSE_STYLE_SLUGS,
)

logger = logging.getLogger(__name__)


class OptionalJWTAuthentication(JWTAuthentication):
    """
    Accept valid JWT Bearer tokens, but treat expired/invalid tokens as anonymous
    on AllowAny endpoints so legacy app clients past the 30-day access token lifetime
    do not hit HTTP 401 'Unable to connect' errors. Never use on IsAuthenticated views.
    """

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except (AuthenticationFailed, InvalidToken, TokenError):
            return None


class ReeveStatusView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        status_data = get_reeve_status()
        return Response(status_data)

@method_decorator(sensitive_post_parameters("user_key", "client_key"), name="dispatch")
@method_decorator(sensitive_variables("user_key", "client_key", "message", "reply_text"), name="post")
class ChatMemoryView(APIView):
    """
    Companion roleplay chat endpoint powered 100% by Reeve memory graph and Groq LLM.
    Strictly ZERO emojis, short WhatsApp-style humanized replies, dynamic first message opening script,
    and temporal date/time anchor.
    Fully isolates Reeve memory namespaces per (user_id, persona_id) and persists chat logs in PostgreSQL.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        """
        Retrieve paginated chat history for a specific (user_id, persona_id) conversation.
        """
        persona_id = request.query_params.get("persona_id", "").strip()
        user_id = (request.user.id if request.user.is_authenticated else request.query_params.get("user_id", "")).strip()
        user_key = (request.headers.get("X-Memory-User-Key") or request.query_params.get("user_key") or "").strip() or None

        if not persona_id or not user_id:
            return Response(
                {"results": [], "count": 0, "page": 1, "has_more": False},
                status=status.HTTP_200_OK,
            )

        # Automatic Client-Key Handover: Migrate any legacy or server-encrypted messages
        # to the client's Zero-Knowledge key on first authenticated contact
        if user_key:
            try:
                migrate_user_messages_to_client_key(user_id, user_key)
            except Exception as exc:
                logger.warning("Error during client-key handover: %s", type(exc).__name__)

        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", 30))))
        except ValueError:
            page_size = 30

        from .models import PersonaChatMessage
        from .serializers import PersonaChatMessageSerializer

        qs = PersonaChatMessage.objects.filter(
            persona_identifier=persona_id,
            user_identifier=user_id,
        ).order_by("-created_at")

        total_count = qs.count()

        # Ingest persona memory into Reeve when user opens the chat for the first time
        if total_count == 0:
            from .models import Persona
            from django.core.exceptions import ValidationError as DjangoValidationError
            try:
                persona_obj = Persona.objects.filter(id=persona_id).first()
            except (ValueError, DjangoValidationError):
                persona_obj = None
            clean_user_id = str(user_id).strip().replace(":", "_").replace("/", "_")
            clean_persona_id = str(persona_id).strip().replace(":", "_").replace("/", "_")
            namespace = f"usr_{clean_user_id}_persona_{clean_persona_id}"

            if persona_obj:
                # 1. Immediately create opening greeting in PostgreSQL (takes ~3ms)
                # Client receives the response instantly without waiting for Reeve
                if persona_obj.greeting and persona_obj.greeting.strip():
                    try:
                        user_obj = request.user if request.user.is_authenticated else None
                        if not user_obj and user_id and user_id != "guest":
                            try:
                                from authentication.models import User
                                user_obj = User.objects.filter(id=user_id).first()
                            except Exception:
                                pass

                        first_bot_msg = PersonaChatMessage.objects.create(
                            user=user_obj,
                            user_identifier=user_id,
                            persona=persona_obj,
                            persona_identifier=persona_id,
                            namespace=namespace,
                            sender="bot",
                            text=encrypt_chat_message(persona_obj.greeting.strip(), user_id=str(user_id), client_key=user_key),
                        )

                        qs = PersonaChatMessage.objects.filter(
                            persona_identifier=persona_id,
                            user_identifier=user_id,
                        ).order_by("-created_at")
                        total_count = 1
                    except Exception as exc:
                        logger.warning(f"Could not persist initial greeting: {exc}")

                # 2. Ingest persona core memory + greeting into Reeve memory graph
                # Processed non-blockingly via Reeve's native PersistWorker & WriteAhead buffer (ASYNC_WRITE_ENABLED=true)
                if persona_obj.memory_prompt and persona_obj.memory_prompt.strip():
                    try:
                        from .reeve_service import store_memory_for_user
                        store_memory_for_user(
                            f"Core Story & Mind of {persona_obj.name}:\n{persona_obj.memory_prompt.strip()}",
                            namespace,
                            user_key=user_key,
                        )
                    except Exception as exc:
                        logger.warning(f"Could not ingest initial persona memory into Reeve: {exc}")

                if persona_obj.greeting and persona_obj.greeting.strip():
                    try:
                        from .reeve_service import store_memory_for_user
                        store_memory_for_user(
                            f"Assistant: {persona_obj.greeting.strip()}",
                            namespace,
                            user_key=user_key,
                        )
                    except Exception:
                        pass

        start = (page - 1) * page_size
        end = start + page_size
        paged_items = list(qs[start:end])
        paged_items.reverse()

        serializer = PersonaChatMessageSerializer(paged_items, many=True)
        decrypted_results = []
        for item in serializer.data:
            item_copy = dict(item)
            item_copy["text"] = decrypt_chat_message(item_copy.get("text", ""), user_id=str(user_id), client_key=user_key)
            resp_meta = item_copy.get("response_metadata") or {}
            raw_variants = resp_meta.get("variants") or []
            if raw_variants and len(raw_variants) > 1:
                item_copy["variants"] = [
                    decrypt_chat_message(v, user_id=str(user_id), client_key=user_key)
                    for v in raw_variants
                ]
                item_copy["active_variant_index"] = resp_meta.get("active_variant_index", len(raw_variants) - 1)
            decrypted_results.append(item_copy)

        from .models import PersonaRelationshipState
        rel_state = PersonaRelationshipState.objects.select_related("custom_response_style").filter(
            user_identifier=user_id,
            persona_identifier=persona_id,
        ).first()
        current_conflict_stage = rel_state.conflict_stage if rel_state else 0
        started_in_conflict = bool(getattr(rel_state, "started_in_conflict", False)) if rel_state else False
        current_story_tone = (getattr(rel_state, "story_tone", "default") if rel_state else "default") or "default"
        active_response_style = (getattr(rel_state, "response_style", "unspecified") if rel_state else "unspecified") or "unspecified"
        active_custom_style = getattr(rel_state, "custom_response_style", None) if rel_state else None
        if active_response_style == "custom" and not active_custom_style:
            active_response_style = "unspecified"

        return Response(
            {
                "results": decrypted_results,
                "count": total_count,
                "page": page,
                "page_size": page_size,
                "has_more": end < total_count,
                "conflict_stage": current_conflict_stage,
                "conflict_level": current_conflict_stage,
                "started_in_conflict": started_in_conflict,
                "story_tone": current_story_tone,
                "response_style": active_response_style,
                "custom_style_id": str(active_custom_style.id) if (active_response_style == "custom" and active_custom_style) else None,
                "custom_style_name": active_custom_style.name if (active_response_style == "custom" and active_custom_style) else "",
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        message = (request.data.get("message") or "").strip()
        is_autonomous_continue = bool(
            request.data.get("is_autonomous_continue")
            or request.data.get("trigger_continue")
            or not message
        )
        persona_id = (request.data.get("persona_id") or "").strip()
        persona_name = (request.data.get("persona_name") or "").strip()

        if not message and not is_autonomous_continue:
            return Response(
                {"error": "Message content cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not persona_id and not persona_name:
            return Response(
                {"error": "Persona identifier is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        client_message_id = (request.data.get("client_message_id") or "").strip()
        edit_message_id = (request.data.get("edit_message_id") or "").strip()
        regenerate_bot_message_id = (request.data.get("regenerate_bot_message_id") or "").strip()
        greeting = request.data.get("greeting", "")
        memory_prompt = request.data.get("memory_prompt", "")
        persona_tagline = (request.data.get("persona_tagline") or "").strip()
        client_time = request.data.get("client_time", "")
        client_timezone = request.data.get("client_timezone", "")
        user_name = (request.data.get("user_name") or "").strip()
        user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or "").strip() or None

        user_id = request.user.id if request.user.is_authenticated else (request.data.get("user_id") or "guest")

        # Resolve user name if not explicitly provided (prioritize latest custom display name over raw OAuth given_name)
        if not user_name:
            if request.user.is_authenticated:
                user_name = getattr(request.user, "name", "") or getattr(request.user, "given_name", "")
            elif user_id and user_id != "guest":
                try:
                    from authentication.models import User
                    u = User.objects.filter(id=user_id).first()
                    if u:
                        user_name = (u.name.split()[0] if u.name else "") or u.name or u.given_name or ""
                except Exception:
                    pass

        # Strict isolation: Combine user_id + persona_id into a unique, deterministic Reeve namespace
        clean_user_id = str(user_id).strip().replace(":", "_").replace("/", "_")
        clean_persona_id = str(persona_id).strip().replace(":", "_").replace("/", "_") if persona_id else "default"
        namespace = f"usr_{clean_user_id}_persona_{clean_persona_id}"

        from .models import PersonaChatMessage

        # Resolve target messages when regenerating a bot reply or editing a user message
        user_msg_to_edit = None
        existing_bot_reply = None
        if regenerate_bot_message_id:
            import uuid as uuid_pkg
            try:
                parsed_bot_uuid = uuid_pkg.UUID(regenerate_bot_message_id)
                existing_bot_reply = PersonaChatMessage.objects.filter(
                    id=parsed_bot_uuid,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="bot",
                ).first()
            except (ValueError, TypeError):
                pass

            if not existing_bot_reply:
                existing_bot_reply = PersonaChatMessage.objects.filter(
                    client_message_id=regenerate_bot_message_id,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="bot",
                ).first()

            if existing_bot_reply:
                prev_turn = PersonaChatMessage.objects.filter(
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    created_at__lt=existing_bot_reply.created_at,
                ).order_by("-created_at").first()

                # Only attach the immediately preceding user message when regenerating a normal reply.
                # If the immediately preceding turn is another bot reply, this was an autonomous continue.
                if prev_turn and prev_turn.sender == "bot":
                    is_autonomous_continue = True
                    message = ""
                elif prev_turn and prev_turn.sender == "user" and not is_autonomous_continue:
                    user_msg_to_edit = prev_turn

        if edit_message_id and not regenerate_bot_message_id:
            import uuid as uuid_pkg
            try:
                parsed_uuid = uuid_pkg.UUID(edit_message_id)
                user_msg_to_edit = PersonaChatMessage.objects.filter(
                    id=parsed_uuid,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="user",
                ).first()
            except (ValueError, TypeError):
                pass

            if not user_msg_to_edit:
                user_msg_to_edit = PersonaChatMessage.objects.filter(
                    client_message_id=edit_message_id,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="user",
                ).first()

            if user_msg_to_edit:
                logger.info(
                    "Processing edit for user message id=%s client_message_id=%s",
                    user_msg_to_edit.id,
                    user_msg_to_edit.client_message_id,
                )
                existing_bot_reply = PersonaChatMessage.objects.filter(
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="bot",
                    created_at__gte=user_msg_to_edit.created_at,
                ).order_by("created_at").first()

        # Client Message ID Idempotency Check (bypassed if editing or regenerating an existing message)
        existing_msg = None
        if client_message_id and not user_msg_to_edit and not regenerate_bot_message_id:
            if is_autonomous_continue:
                bot_reply = PersonaChatMessage.objects.filter(
                    client_message_id=client_message_id,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="bot",
                ).first()
                if bot_reply:
                    replay_reply = decrypt_chat_message(
                        bot_reply.text,
                        user_id=str(user_id),
                        client_key=user_key,
                    )
                    return Response(
                        {
                            "id": str(bot_reply.id),
                            "user_message_id": None,
                            "client_message_id": client_message_id,
                            "reply": replay_reply,
                            "conflict_stage": bot_reply.conflict_stage,
                            "conflict_level": bot_reply.conflict_stage,
                            "context": "",
                            "namespace": namespace,
                            "persona_id": persona_id,
                            "user_id": str(user_id),
                            "metadata": bot_reply.response_metadata or {},
                        },
                        status=status.HTTP_200_OK,
                    )
            else:
                existing_msg = PersonaChatMessage.objects.filter(
                    client_message_id=client_message_id,
                    user_identifier=str(user_id),
                    persona_identifier=str(persona_id),
                    sender="user",
                ).first()
                if existing_msg:
                    logger.info(
                        "Idempotency hit for client_message_id=%s",
                        client_message_id,
                    )
                    # New records: exact user-to-bot request ID association.
                    bot_reply = PersonaChatMessage.objects.filter(
                        client_message_id=client_message_id,
                        user_identifier=str(user_id),
                        persona_identifier=str(persona_id),
                        sender="bot",
                    ).order_by("created_at").first()

                    # Backward compatibility for older bot messages that did not
                    # store client_message_id.
                    if bot_reply is None:
                        bot_reply = PersonaChatMessage.objects.filter(
                            user_identifier=str(user_id),
                            persona_identifier=str(persona_id),
                            sender="bot",
                            client_message_id="",
                            created_at__gte=existing_msg.created_at,
                        ).order_by("created_at").first()

                    if bot_reply:
                        replay_reply = decrypt_chat_message(
                            bot_reply.text,
                            user_id=str(user_id),
                            client_key=user_key,
                        )
                        return Response(
                            {
                                "id": str(bot_reply.id),
                                "user_message_id": str(existing_msg.id) if existing_msg else None,
                                "client_message_id": client_message_id,
                                "reply": replay_reply,
                                "conflict_stage": bot_reply.conflict_stage,
                                "conflict_level": bot_reply.conflict_stage,
                                "context": "",
                                "namespace": namespace,
                                "persona_id": persona_id,
                                "user_id": str(user_id),
                                "metadata": bot_reply.response_metadata or {},
                            },
                            status=status.HTTP_200_OK,
                        )
                    else:
                        # Incomplete turn from a previous attempt: user message was persisted,
                        # but bot reply was not generated/saved (e.g. timeout or disconnect).
                        # Resume this turn and generate the bot reply on retry instead of rejecting with 409!
                        logger.info(
                            "Incomplete chat turn for client_message_id=%s. Resuming reply generation on retry.",
                            client_message_id,
                        )

        # Resolve persona from database if persona_id is provided
        persona_obj = None
        persona_age = None
        if persona_id:
            try:
                from .models import Persona
                from django.db.models import F
                persona_obj = Persona.objects.filter(id=persona_id).first()
                if persona_obj:
                    persona_age = persona_obj.age
                    if not persona_name:
                        persona_name = persona_obj.name
                    if not greeting:
                        greeting = persona_obj.greeting
                    if not memory_prompt:
                        memory_prompt = persona_obj.memory_prompt
                    if not persona_tagline:
                        persona_tagline = persona_obj.tagline
                    # Increment chat count
                    Persona.objects.filter(id=persona_id).update(chats_count=F("chats_count") + 1)
            except Exception:
                pass

        if not persona_name:
            persona_name = "Companion"
        canonical_persona_name = persona_obj.name if persona_obj and persona_obj.name else persona_name

        # Resolve User model instance
        user_obj = request.user if request.user.is_authenticated else None
        if not user_obj and user_id and user_id != "guest":
            try:
                from authentication.models import User
                user_obj = User.objects.filter(id=user_id).first()
            except Exception:
                pass

        # Override persona personality & greeting with per-user customization if one exists
        from .models import Persona, PersonaRelationshipState, UserPersonaCustomization
        user_custom = None
        try:
            user_custom = UserPersonaCustomization.objects.filter(
                user_identifier=str(user_id),
                persona_identifier=str(persona_id),
            ).first()
            if user_custom:
                if user_custom.custom_greeting:
                    greeting = user_custom.custom_greeting
                if user_custom.custom_memory_prompt:
                    memory_prompt = user_custom.custom_memory_prompt
                if user_custom.custom_name:
                    persona_name = user_custom.custom_name
                if user_custom.custom_tagline:
                    persona_tagline = user_custom.custom_tagline
        except Exception as exc:
            logger.warning("Error checking user persona customization: %s", exc)

        # Fetch or initialize relationship conflict state for this specific user & persona
        rel_state, rel_created = PersonaRelationshipState.objects.select_related("custom_response_style").get_or_create(
            user_identifier=str(user_id),
            persona_identifier=str(persona_id),
        )
        if rel_created:
            initial_stage = 0
            has_custom_backstory = bool(
                user_custom and (user_custom.custom_memory_prompt or user_custom.custom_greeting)
            )
            if has_custom_backstory:
                detected_stage = classify_initial_conflict_stage_with_bedrock(
                    memory_prompt=memory_prompt,
                    greeting=greeting,
                    persona_tagline=persona_tagline,
                )
                if detected_stage in (0, 2):
                    initial_stage = detected_stage
            elif persona_obj is not None:
                if persona_obj.initial_conflict_stage is None:
                    detected_stage = classify_initial_conflict_stage_with_bedrock(
                        memory_prompt=persona_obj.memory_prompt,
                        greeting=persona_obj.greeting,
                        persona_tagline=persona_obj.tagline,
                    )
                    if detected_stage in (0, 2):
                        Persona.objects.filter(
                            id=persona_obj.id,
                            initial_conflict_stage__isnull=True,
                        ).update(initial_conflict_stage=detected_stage)
                        persona_obj.initial_conflict_stage = detected_stage
                        initial_stage = detected_stage
                else:
                    initial_stage = int(persona_obj.initial_conflict_stage)

            if initial_stage > 0:
                rel_state.conflict_stage = initial_stage
                rel_state.started_in_conflict = True
                rel_state.save(update_fields=["conflict_stage", "started_in_conflict", "updated_at"])

        current_conflict_stage = rel_state.conflict_stage
        started_in_conflict = bool(getattr(rel_state, "started_in_conflict", False))
        current_story_tone = getattr(rel_state, "story_tone", "default") or "default"
        active_response_style = getattr(rel_state, "response_style", "unspecified") or "unspecified"
        active_custom_style = getattr(rel_state, "custom_response_style", None)
        if active_response_style == "custom" and not active_custom_style:
            active_response_style = "unspecified"
        custom_style_instruction = (
            active_custom_style.instruction
            if (active_response_style == "custom" and active_custom_style)
            else ""
        )

        # Fetch up to 10 recent messages from PostgreSQL for immediate conversational continuity.
        exclude_turn_ids = []
        if user_msg_to_edit:
            exclude_turn_ids.append(user_msg_to_edit.id)
        if existing_bot_reply:
            exclude_turn_ids.append(existing_bot_reply.id)

        turns_filter = PersonaChatMessage.objects.filter(
            user_identifier=str(user_id),
            persona_identifier=str(persona_id),
        )
        if exclude_turn_ids:
            turns_filter = turns_filter.exclude(id__in=exclude_turn_ids)

        recent_turns_qs = list(turns_filter.order_by("-created_at")[:10])
        recent_turns_qs.reverse()
        conversation_history = [
            {
                "role": "user" if m.sender == "user" else "assistant",
                "content": decrypt_chat_message(m.text, user_id=str(user_id), client_key=user_key),
            }
            for m in recent_turns_qs
        ]

        # Automatic Client-Key Handover on post
        if user_key:
            try:
                migrate_user_messages_to_client_key(str(user_id), user_key)
            except Exception as exc:
                logger.warning("Error during client-key handover on post: %s", type(exc).__name__)

        # 1. Store or update user message in PostgreSQL (skipped during autonomous continue)
        user_msg_record = None
        newly_created_user_msg = False
        if not is_autonomous_continue:
            if user_msg_to_edit:
                try:
                    if not regenerate_bot_message_id:
                        encrypted_user_msg = encrypt_chat_message(message, user_id=str(user_id), client_key=user_key)
                        user_msg_to_edit.text = encrypted_user_msg
                        if client_message_id:
                            user_msg_to_edit.client_message_id = client_message_id
                        user_msg_to_edit.save(update_fields=["text", "client_message_id"])
                        logger.info("Updated edited message in PostgreSQL id=%s", user_msg_to_edit.id)
                    user_msg_record = user_msg_to_edit
                except Exception as e:
                    logger.warning(f"Could not update edited user message in DB: {e}")
            elif existing_msg:
                user_msg_record = existing_msg
            elif not regenerate_bot_message_id:
                # Clean up any trailing orphaned incomplete user message at the tail of the conversation
                # so retrying never leaves duplicate or unanswered user messages in PostgreSQL
                try:
                    last_turn = PersonaChatMessage.objects.filter(
                        user_identifier=str(user_id),
                        persona_identifier=str(persona_id),
                    ).order_by("-created_at").first()
                    if last_turn and last_turn.sender == "user":
                        has_subsequent_reply = PersonaChatMessage.objects.filter(
                            user_identifier=str(user_id),
                            persona_identifier=str(persona_id),
                            sender="bot",
                            created_at__gte=last_turn.created_at,
                        ).exists()
                        if not has_subsequent_reply:
                            logger.info(
                                "Cleaning up trailing orphaned incomplete user message id=%s before creating turn.",
                                last_turn.id,
                            )
                            last_turn.delete()
                except Exception as exc:
                    logger.warning(f"Error checking trailing incomplete turn: {exc}")

                try:
                    encrypted_user_msg = encrypt_chat_message(message, user_id=str(user_id), client_key=user_key)
                    user_msg_record = PersonaChatMessage.objects.create(
                        user=user_obj,
                        user_identifier=str(user_id),
                        persona=persona_obj,
                        persona_identifier=str(persona_id),
                        namespace=namespace,
                        sender="user",
                        text=encrypted_user_msg,
                        conflict_stage=current_conflict_stage,
                        client_message_id=client_message_id,
                    )
                    newly_created_user_msg = True
                except Exception as e:
                    logger.warning(f"Could not persist user message to DB: {e}")

        # 2. Generate companion reply (single-prompt roleplay engine with Reeve memory and Postgres history)
        reply_length = (
            request.data.get("reply_length")
            or (getattr(user_obj, "reply_length", None) if user_obj else None)
            or "default"
        )
        if isinstance(reply_length, str):
            reply_length = reply_length.strip().lower()
        if reply_length not in ("default", "short", "long"):
            reply_length = "default"

        is_regenerate = bool(regenerate_bot_message_id and existing_bot_reply)
        raw_direction = request.data.get("regenerate_direction", "")
        if raw_direction is None:
            raw_direction = ""
        if not isinstance(raw_direction, str):
            return Response(
                {"error": "regenerate_direction must be a string."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        clean_regenerate_direction = (
            " ".join(raw_direction.split())[:240].strip()
            if is_regenerate
            else ""
        )
        rejected_variants = []
        if is_regenerate:
            raw_existing_variants = list((existing_bot_reply.response_metadata or {}).get("variants") or [])
            if not raw_existing_variants and existing_bot_reply.text:
                raw_existing_variants = [existing_bot_reply.text]
            for raw_variant in raw_existing_variants:
                if not raw_variant:
                    continue
                decrypted_variant = decrypt_chat_message(
                    raw_variant,
                    user_id=str(user_id),
                    client_key=user_key,
                ).strip()
                if (
                    decrypted_variant
                    and not decrypted_variant.startswith("[🔒")
                    and not decrypted_variant.startswith("[Decryption Error")
                ):
                    rejected_variants.append(decrypted_variant)

        try:
            result = generate_companion_reply(
                message=message,
                namespace=namespace,
                persona_name=persona_name,
                persona_age=persona_age,
                persona_tagline=persona_tagline,
                greeting=greeting,
                memory_prompt=memory_prompt,
                client_time=client_time,
                client_timezone=client_timezone,
                user_name=user_name,
                conversation_history=conversation_history,
                current_conflict_stage=current_conflict_stage,
                started_in_conflict=started_in_conflict,
                user_key=user_key,
                persist_exchange_to_memory=False,
                reply_length=reply_length,
                is_autonomous_continue=is_autonomous_continue,
                story_tone=current_story_tone,
                is_regenerate=is_regenerate,
                rejected_variants=rejected_variants,
                regenerate_direction=clean_regenerate_direction,
                response_style=active_response_style,
                custom_style_instruction=custom_style_instruction,
                metric_user_id=str(user_id) if user_id else "",
                metric_persona_id=str(persona_id) if persona_id else "",
                metric_persona_name=canonical_persona_name,
            )

            if result.get("success") is False:
                error_info = result.get("error", {})
                logger.error(
                    "Companion generation failed. namespace=%s error=%s",
                    namespace,
                    error_info,
                )
                # Rollback unfulfilled user message if newly created to keep database persisted chat clean
                if newly_created_user_msg and user_msg_record:
                    try:
                        user_msg_record.delete()
                    except Exception:
                        pass
                return Response(
                    {
                        "error": "Unable to generate a companion response.",
                        "code": error_info.get("code", "COMPANION_GENERATION_FAILED"),
                    },
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            reply_text = result.get("reply", "").strip()
            if not reply_text:
                if newly_created_user_msg and user_msg_record:
                    try:
                        user_msg_record.delete()
                    except Exception:
                        pass
                return Response(
                    {"error": "Failed to generate companion reply from model"},
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            new_conflict_stage = result.get(
                "conflict_stage",
                current_conflict_stage,
            )
            resulting_story_tone = result.get("story_tone", current_story_tone)

            try:
                with transaction.atomic():
                    # Persist updated conflict stage and immediate tone escalation only after a usable reply exists
                    update_rel_fields = []
                    if rel_state.conflict_stage != new_conflict_stage:
                        rel_state.conflict_stage = new_conflict_stage
                        update_rel_fields.append("conflict_stage")
                    if getattr(rel_state, "story_tone", None) != resulting_story_tone:
                        rel_state.story_tone = resulting_story_tone
                        update_rel_fields.append("story_tone")
                    if update_rel_fields:
                        update_rel_fields.append("updated_at")
                        rel_state.save(update_fields=update_rel_fields)

                    response_metadata = {
                        "engine": "single_prompt_roleplay",
                        "model": result.get("model", ""),
                    }

                    # Store or update bot response in PostgreSQL
                    old_reply_encrypted = existing_bot_reply.text if existing_bot_reply else None
                    encrypted_bot_msg = encrypt_chat_message(
                        reply_text,
                        user_id=str(user_id),
                        client_key=user_key,
                    )
                    if existing_bot_reply:
                        resp_meta = dict(existing_bot_reply.response_metadata or {})
                        raw_variants = list(resp_meta.get("variants") or [])
                        if not raw_variants:
                            raw_variants = [existing_bot_reply.text]

                        raw_variants.append(encrypted_bot_msg)
                        active_variant_idx = len(raw_variants) - 1

                        resp_meta["engine"] = "single_prompt_roleplay"
                        resp_meta["model"] = result.get("model", "")
                        resp_meta["variants"] = raw_variants
                        resp_meta["active_variant_index"] = active_variant_idx
                        resp_meta["reply_length"] = reply_length

                        existing_bot_reply.text = encrypted_bot_msg
                        existing_bot_reply.conflict_stage = new_conflict_stage
                        if client_message_id:
                            existing_bot_reply.client_message_id = client_message_id
                        existing_bot_reply.response_metadata = resp_meta
                        existing_bot_reply.save(update_fields=["text", "conflict_stage", "client_message_id", "response_metadata"])
                        bot_msg_id = str(existing_bot_reply.id)
                        response_metadata = resp_meta

                        decrypted_variants = [
                            decrypt_chat_message(v, user_id=str(user_id), client_key=user_key)
                            for v in raw_variants
                        ]
                        logger.info(
                            "Appended variant %d to bot response id=%s namespace=%s",
                            len(raw_variants),
                            bot_msg_id,
                            namespace,
                        )
                    else:
                        response_metadata = {
                            "engine": "single_prompt_roleplay",
                            "model": result.get("model", ""),
                            "variants": [encrypted_bot_msg],
                            "active_variant_index": 0,
                            "reply_length": reply_length,
                        }
                        bot_msg_record = PersonaChatMessage.objects.create(
                            user=user_obj,
                            user_identifier=str(user_id),
                            persona=persona_obj,
                            persona_identifier=str(persona_id),
                            namespace=namespace,
                            sender="bot",
                            text=encrypted_bot_msg,
                            conflict_stage=new_conflict_stage,
                            client_message_id=client_message_id,
                            response_metadata=response_metadata,
                        )
                        bot_msg_id = str(bot_msg_record.id)
                        active_variant_idx = 0
                        decrypted_variants = [reply_text]
                        logger.info(
                            "Persisted conversation turn namespace=%s bot_msg_id=%s",
                            namespace,
                            bot_msg_id,
                        )

                    # Publish the completed exchange to Reeve after PostgreSQL transaction commits
                    def store_committed_exchange():
                        try:
                            if old_reply_encrypted and old_reply_encrypted != encrypted_bot_msg:
                                from .reeve_service import delete_memory_for_message
                                old_reply_decrypted = decrypt_chat_message(old_reply_encrypted, user_id=str(user_id), client_key=user_key)
                                delete_memory_for_message(old_reply_decrypted, namespace=namespace, sender="bot", user_key=user_key)

                            mem_entry = (
                                f"Assistant: {reply_text}"
                                if is_autonomous_continue or (is_regenerate and not user_msg_record)
                                else f"User: {message.strip()}\nAssistant: {reply_text}"
                            )
                            store_memory_for_user(
                                mem_entry,
                                namespace,
                                user_key=user_key,
                            )
                        except Exception:
                            logger.exception(
                                "Committed chat turn could not be stored in Reeve (namespace=%s).",
                                namespace,
                            )

                    transaction.on_commit(store_committed_exchange)

            except Exception as e:
                logger.exception("Failed to commit conversation turn in PostgreSQL: %s", e)
                if newly_created_user_msg and user_msg_record:
                    try:
                        user_msg_record.delete()
                    except Exception:
                        pass
                return Response(
                    {
                        "error": "Failed to persist conversation turn.",
                        "code": "CONVERSATION_PERSISTENCE_FAILED",
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            return Response(
                {
                    "id": bot_msg_id,
                    "user_message_id": str(user_msg_record.id) if user_msg_record else None,
                    "client_message_id": client_message_id,
                    "reply": reply_text,
                    "variants": decrypted_variants,
                    "active_variant_index": active_variant_idx,
                    "conflict_stage": new_conflict_stage,
                    "conflict_level": new_conflict_stage,
                    "started_in_conflict": started_in_conflict,
                    "story_tone": resulting_story_tone,
                    "response_style": active_response_style,
                    "custom_style_id": str(active_custom_style.id) if (active_response_style == "custom" and active_custom_style) else None,
                    "custom_style_name": active_custom_style.name if (active_response_style == "custom" and active_custom_style) else "",
                    "context": result.get("context", ""),
                    "namespace": namespace,
                    "persona_id": persona_id,
                    "user_id": str(user_id),
                    "reply_length": reply_length,
                    "metadata": response_metadata,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error("Companion chat error: %s", type(e).__name__)
            return Response(
                {"error": "Companion chat service encountered an error."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def delete(self, request):
        """
        Permanently delete an individual chat message from PostgreSQL.
        Strictly verifies ownership: user can only delete messages from their own conversation.
        """
        message_id = (request.query_params.get("message_id") or request.data.get("message_id", "")).strip()
        user_id = (request.user.id if request.user.is_authenticated else (request.query_params.get("user_id") or request.data.get("user_id", ""))).strip()

        if not message_id:
            return Response({"error": "message_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        if not user_id:
            return Response({"error": "user_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        import uuid as uuid_pkg
        from django.db import transaction
        from .models import PersonaChatMessage

        parsed_uuid = None
        try:
            parsed_uuid = uuid_pkg.UUID(message_id)
        except (ValueError, TypeError):
            pass

        if parsed_uuid:
            msg_qs = PersonaChatMessage.objects.filter(id=parsed_uuid, user_identifier=str(user_id))
        else:
            msg_qs = PersonaChatMessage.objects.filter(
                client_message_id=message_id,
                user_identifier=str(user_id),
                sender="user",
            )
            if not msg_qs.exists():
                msg_qs = PersonaChatMessage.objects.filter(
                    client_message_id=message_id,
                    user_identifier=str(user_id),
                )

        target_msg = msg_qs.first()
        if not target_msg:
            return Response(
                {"error": "Message not found or unauthorized to delete"},
                status=status.HTTP_404_NOT_FOUND,
            )

        deleted_id = str(target_msg.id)
        namespace = target_msg.namespace
        sender = target_msg.sender
        user_key = (request.headers.get("X-Memory-User-Key") or request.query_params.get("user_key") or request.data.get("user_key") or "").strip() or None

        # Decrypt message content before deleting row from PostgreSQL
        from .crypto import decrypt_chat_message
        deleted_text = decrypt_chat_message(target_msg.text, user_id=str(user_id), client_key=user_key)

        with transaction.atomic():
            target_msg.delete()

        # Level 2 Deletion: Prune Reeve Memory Graph and WriteBuffer
        reeve_pruned = 0
        try:
            from .reeve_service import delete_memory_for_message
            reeve_pruned = delete_memory_for_message(
                deleted_text,
                namespace=namespace,
                sender=sender,
                user_key=user_key,
            )
        except Exception as exc:
            logger.warning("Could not prune Reeve memory for message id=%s: %s", deleted_id, exc)

        logger.info("Deleted chat message id=%s (Reeve episodes pruned: %d) for user=%s", deleted_id, reeve_pruned, user_id)
        return Response(
            {"success": True, "deleted_id": deleted_id, "reeve_episodes_pruned": reeve_pruned},
            status=status.HTTP_200_OK,
        )

    def patch(self, request):
        """
        Switch active response variant for a regenerated bot message, OR
        edit a persona's response in-place and synchronize both PostgreSQL and Reeve memory graph.
        """
        message_id = (request.data.get("message_id") or request.query_params.get("message_id", "")).strip()
        user_id = (request.user.id if request.user.is_authenticated else (request.data.get("user_id") or request.query_params.get("user_id", ""))).strip()
        new_text = (request.data.get("text") or "").strip()
        variant_index = request.data.get("variant_index")

        if not message_id:
            return Response({"error": "message_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        if not user_id:
            return Response({"error": "user_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        if not new_text and variant_index is None:
            return Response({"error": "Either 'text' to edit or 'variant_index' to switch is required"}, status=status.HTTP_400_BAD_REQUEST)

        import uuid as uuid_pkg
        from .models import PersonaChatMessage
        from .crypto import encrypt_chat_message, decrypt_chat_message
        user_key = (request.headers.get("X-Memory-User-Key") or request.query_params.get("user_key") or request.data.get("user_key") or "").strip() or None

        target_msg = None
        try:
            parsed_uuid = uuid_pkg.UUID(message_id)
            target_msg = PersonaChatMessage.objects.filter(
                id=parsed_uuid,
                user_identifier=str(user_id),
                sender="bot",
            ).first()
        except (ValueError, TypeError):
            pass

        if not target_msg:
            target_msg = PersonaChatMessage.objects.filter(
                client_message_id=message_id,
                user_identifier=str(user_id),
                sender="bot",
            ).first()

        if not target_msg:
            return Response({"error": "Bot message not found or unauthorized"}, status=status.HTTP_404_NOT_FOUND)

        # -------------------------------------------------------------------------
        # Branch A: In-place edit of persona response by user
        # -------------------------------------------------------------------------
        if new_text:
            old_decrypted_text = decrypt_chat_message(target_msg.text, user_id=str(user_id), client_key=user_key)
            encrypted_new_text = encrypt_chat_message(new_text, user_id=str(user_id), client_key=user_key)
            target_msg.text = encrypted_new_text

            resp_meta = dict(target_msg.response_metadata or {})
            variants = resp_meta.get("variants") or []
            active_idx = resp_meta.get("active_variant_index", 0)
            if variants:
                if 0 <= active_idx < len(variants):
                    variants[active_idx] = encrypted_new_text
                else:
                    variants.append(encrypted_new_text)
                resp_meta["variants"] = variants
                resp_meta["active_variant_index"] = active_idx
                target_msg.response_metadata = resp_meta

            target_msg.save(update_fields=["text", "response_metadata"])

            # Synchronize Reeve Long-Term Memory with the edited text
            try:
                user_msg = PersonaChatMessage.objects.filter(
                    user_identifier=str(user_id),
                    persona_identifier=target_msg.persona_identifier,
                    sender="user",
                    created_at__lte=target_msg.created_at,
                ).order_by("-created_at").first()

                from .reeve_service import delete_memory_for_message, store_memory_for_user

                # Prune old bot response from Reeve memory graph and write buffer
                delete_memory_for_message(
                    old_decrypted_text,
                    namespace=target_msg.namespace,
                    sender="bot",
                    user_key=user_key,
                )

                # Ingest updated persona text into Reeve
                if user_msg:
                    user_text = decrypt_chat_message(user_msg.text, user_id=str(user_id), client_key=user_key)
                    store_memory_for_user(
                        f"User: {user_text.strip()}\nAssistant: {new_text.strip()}",
                        target_msg.namespace,
                        user_key=user_key,
                    )
                else:
                    store_memory_for_user(
                        f"Assistant: {new_text.strip()}",
                        target_msg.namespace,
                        user_key=user_key,
                    )
            except Exception as exc:
                logger.warning("Could not sync Reeve memory for edited bot response: %s", exc)

            logger.info(
                "Edited bot message id=%s in PostgreSQL and Reeve for user=%s",
                target_msg.id,
                user_id,
            )

            decrypted_variants = [
                decrypt_chat_message(v, user_id=str(user_id), client_key=user_key)
                for v in variants
            ] if variants else [new_text]

            return Response(
                {
                    "success": True,
                    "message_id": str(target_msg.id),
                    "text": new_text,
                    "variants": decrypted_variants,
                    "variants_count": len(decrypted_variants),
                },
                status=status.HTTP_200_OK,
            )

        # -------------------------------------------------------------------------
        # Branch B: Switch active variant (0-indexed)
        # -------------------------------------------------------------------------
        try:
            variant_index = int(variant_index)
        except (ValueError, TypeError):
            return Response({"error": "variant_index must be an integer"}, status=status.HTTP_400_BAD_REQUEST)

        resp_meta = dict(target_msg.response_metadata or {})
        variants = resp_meta.get("variants") or []

        if not variants:
            return Response({"error": "Message has no variants to switch"}, status=status.HTTP_400_BAD_REQUEST)

        if variant_index < 0 or variant_index >= len(variants):
            return Response({"error": f"variant_index out of range (0..{len(variants)-1})"}, status=status.HTTP_400_BAD_REQUEST)

        chosen_variant_encrypted = variants[variant_index]
        target_msg.text = chosen_variant_encrypted
        resp_meta["active_variant_index"] = variant_index
        target_msg.response_metadata = resp_meta
        target_msg.save(update_fields=["text", "response_metadata"])

        decrypted_text = decrypt_chat_message(chosen_variant_encrypted, user_id=str(user_id), client_key=user_key)
        decrypted_variants = [
            decrypt_chat_message(v, user_id=str(user_id), client_key=user_key)
            for v in variants
        ]

        # Synchronize Reeve Long-Term Memory with the selected variant
        try:
            user_msg = PersonaChatMessage.objects.filter(
                user_identifier=str(user_id),
                persona_identifier=target_msg.persona_identifier,
                sender="user",
                created_at__lte=target_msg.created_at,
            ).order_by("-created_at").first()

            from .reeve_service import delete_memory_for_message, store_memory_for_user

            for i, v in enumerate(variants):
                if i != variant_index:
                    unselected_decrypted = decrypt_chat_message(v, user_id=str(user_id), client_key=user_key)
                    if unselected_decrypted and unselected_decrypted != decrypted_text:
                        delete_memory_for_message(
                            unselected_decrypted,
                            namespace=target_msg.namespace,
                            sender="bot",
                            user_key=user_key,
                        )

            is_autonomous_bot_turn = bool(
                user_msg
                and PersonaChatMessage.objects.filter(
                    user_identifier=str(user_id),
                    persona_identifier=target_msg.persona_identifier,
                    sender="bot",
                    created_at__gt=user_msg.created_at,
                    created_at__lt=target_msg.created_at,
                ).exists()
            )
            if user_msg and not is_autonomous_bot_turn:
                user_text = decrypt_chat_message(user_msg.text, user_id=str(user_id), client_key=user_key)
                mem_entry = f"User: {user_text.strip()}\nAssistant: {decrypted_text}"
            else:
                mem_entry = f"Assistant: {decrypted_text}"

            store_memory_for_user(
                mem_entry,
                target_msg.namespace,
                user_key=user_key,
            )
        except Exception as exc:
            logger.warning("Could not sync Reeve memory for switched variant: %s", exc)

        logger.info(
            "Switched bot message id=%s to variant %d/%d in PostgreSQL for user=%s",
            target_msg.id,
            variant_index + 1,
            len(variants),
            user_id,
        )

        return Response(
            {
                "success": True,
                "message_id": str(target_msg.id),
                "text": decrypted_text,
                "active_variant_index": variant_index,
                "variants": decrypted_variants,
                "variants_count": len(variants),
            },
            status=status.HTTP_200_OK,
        )

class StoreMemoryView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        text = request.data.get("text", "").strip()
        if not text:
            return Response({"error": "text is required"}, status=status.HTTP_400_BAD_REQUEST)

        user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or request.query_params.get("user_key") or "").strip() or None
        res = store_memory_for_user(text, request.user.namespace, user_key=user_key)
        return Response({"status": "stored", "namespace": request.user.namespace, "result": res})

class QueryMemoryView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        question = request.data.get("question", "").strip()
        if not question:
            return Response({"error": "question is required"}, status=status.HTTP_400_BAD_REQUEST)

        user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or request.query_params.get("user_key") or "").strip() or None
        answer = query_memory_for_user(question, request.user.namespace, user_key=user_key)
        context = retrieve_context_for_user(question, request.user.namespace, user_key=user_key)
        return Response({
            "answer": answer,
            "context": context,
            "namespace": request.user.namespace,
        })

class ClearMemoryView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        clear_user_memories(request.user.namespace)
        return Response({"status": "cleared", "namespace": request.user.namespace})


class BotImageUploadView(APIView):
    """
    Uploads bot avatar to AWS S3.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        import os
        import uuid
        import boto3

        import base64
        import io

        file_obj = request.FILES.get('image')
        image_b64 = request.data.get('image_base64')

        if not file_obj and not image_b64:
            return Response({"error": "No image provided"}, status=status.HTTP_400_BAD_REQUEST)

        if image_b64:
            # Decode base64
            if ',' in image_b64:
                image_b64 = image_b64.split(',', 1)[1]
            image_data = base64.b64decode(image_b64)
            file_stream = io.BytesIO(image_data)
            filename = f"bot_pictures/{uuid.uuid4().hex}.jpg"
            content_type = 'image/jpeg'
        else:
            ext = file_obj.name.split('.')[-1].lower() if '.' in file_obj.name else 'jpg'
            filename = f"bot_pictures/{uuid.uuid4().hex}.{ext}"
            content_type = file_obj.content_type or 'image/jpeg'
            file_stream = file_obj

        s3 = boto3.client(
            's3',
            aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
            aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
            region_name=os.getenv('AWS_REGION', 'us-west-2')
        )
        bucket = 'reeve-devpilot-downloads-309490998255'

        try:
            s3.upload_fileobj(
                file_stream,
                bucket,
                filename,
                ExtraArgs={'ContentType': content_type}
            )
            region = os.getenv('AWS_REGION', 'us-west-2')
            image_url = f"https://{bucket}.s3.{region}.amazonaws.com/{filename}"
            return Response({
                "url": image_url,
                "key": filename,
                "success": True
            })
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class GenerateAvatarPersonaView(APIView):
    """
    Generates avatar personas, names, first messages (scene openers), and rich character memory profiles
    using Groq (qwen/qwen3.8-27b) with Bedrock fallback for immersive romantic and companion dynamics
    (e.g. girlfriend, boyfriend, husband, roommate, enemies-to-lovers, blind date).
    """
    permission_classes = [AllowAny]

    def post(self, request):
        import os
        import json
        import re
        import requests
        from django.conf import settings
        from response_generator import strip_emojis

        field = request.data.get("field", "all")
        avatar_name = (request.data.get("name") or "").strip()
        tagline = (request.data.get("tagline") or "").strip()

        char_desc = f"{avatar_name} ({tagline})" if avatar_name and tagline else (avatar_name or tagline or "a compelling romantic companion")

        if field == "name":
            system_prompt = (
                "You are an expert character designer for Closi, an intimate AI companion and relationship roleplay platform. "
                "The app is designed for deep romantic and emotional connections between user and persona "
                "(such as affectionate girlfriend, protective boyfriend, devoted husband or wife, sassy flirty roommate, enemies-to-lovers rival, or charming blind date). "
                "NEVER generate corporate, robotic, assistant, or professional resume personas. "
                "Suggest 1 unique persona name, a realistic age (integer between 20 and 28), and an evocative relationship tagline capturing their dynamic with the user. "
                "STRICT RULE: Absolutely ZERO emojis anywhere. "
                "Respond ONLY in valid JSON: {\"name\": \"...\", \"age\": 22, \"tagline\": \"...\"}"
            )
            user_prompt = "Give me 1 creative romantic companion name, age, and relationship tagline."
        elif field == "greeting":
            system_prompt = (
                f"You are crafting the opening first message for the character {char_desc}. "
                "Write an immersive opening scene starter that immediately hooks the user into the roleplay. "
                "Combine vivid narrative actions in asterisks *...* (what the character is doing, physical gestures, setting the scene) "
                "with their spoken dialogue to establish their chemistry and dynamic with the user. "
                "Keep it timeless (do not assume morning or bedtime unless specified in their premise). "
                "STRICT RULE: Absolutely ZERO emojis. "
                "Respond ONLY in valid JSON: {\"greeting\": \"...\"}"
            )
            user_prompt = "Write the opening scene and first message for this character."
        elif field == "memory":
            system_prompt = (
                f"You are defining the core backstory and memory profile for {char_desc}. "
                "Closi is a character roleplay app for romantic and interpersonal connections. "
                "NEVER write a corporate resume or clinical bullet points. "
                "Write a rich character mind and relationship profile covering:\n"
                "- Relationship & Dynamic with the user (e.g. girlfriend, boyfriend, roommate with unspoken feelings, rival, spouse)\n"
                "- Personality, Quirks & Emotional Reactions (how they behave when happy, shy, teasing, or protective)\n"
                "- Core memories and shared lore with the user\n"
                "- Conversational Tone (casual texting style, zero emojis)\n"
                "STRICT RULE: Absolutely ZERO emojis. "
                "Respond ONLY in valid JSON: {\"memory\": \"...\"}"
            )
            user_prompt = "Generate the character memory and backstory profile."
        else:
            system_prompt = (
                "You are an expert character designer for Closi, an intimate AI companion and relationship roleplay platform. "
                "Generate a complete romantic companion profile (such as girlfriend, boyfriend, roommate, husband, or rival). "
                "NEVER generate professional or corporate personas. "
                "Include:\n"
                "1. name\n"
                "2. age (integer between 20 and 28)\n"
                "3. tagline (relationship dynamic)\n"
                "4. greeting (immersive opening scene with *actions* and dialogue)\n"
                "5. memory (rich character mind, dynamic, quirks, and texting tone)\n"
                "STRICT RULE: Absolutely ZERO emojis. "
                "Respond ONLY in valid JSON: {\"name\": \"...\", \"age\": 22, \"tagline\": \"...\", \"greeting\": \"...\", \"memory\": \"...\"}"
            )
            user_prompt = "Generate a complete companion profile."

        # 1. Primary Engine: Groq LLM (High speed, creative roleplay, guaranteed JSON format)
        groq_api_key = getattr(settings, "GROQ_API_KEY", "") or os.environ.get("GROQ_API_KEY", "")
        llm_base_url = (getattr(settings, "LLM_BASE_URL", "") or os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1")).rstrip("/")
        llm_model = getattr(settings, "LLM_MODEL", "") or os.environ.get("LLM_MODEL", "qwen/qwen3.8-27b")

        if groq_api_key:
            try:
                payload = {
                    "model": llm_model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": 0.85,
                    "max_tokens": 500,
                    "response_format": {"type": "json_object"},
                }
                resp = requests.post(
                    f"{llm_base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {groq_api_key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=15,
                )
                if resp.status_code == 200:
                    content_str = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(content_str)
                    for k, v in parsed.items():
                        if isinstance(v, str):
                            parsed[k] = strip_emojis(v).strip()
                    return Response(parsed)
            except Exception as e:
                logger.warning(f"Groq persona generation error, falling back to Bedrock: {e}")

        # 2. Fallback Engine: AWS Bedrock Llama 3.1
        try:
            import boto3
            aws_access_key = os.getenv("AWS_ACCESS_KEY_ID")
            aws_secret_key = os.getenv("AWS_SECRET_ACCESS_KEY")
            aws_region = os.getenv("AWS_REGION", "us-west-2")
            model_id = os.getenv("BEDROCK_SMALL_MODEL_ID", "meta.llama3-1-8b-instruct-v1:0")

            client = boto3.client(
                "bedrock-runtime",
                aws_access_key_id=aws_access_key,
                aws_secret_access_key=aws_secret_key,
                region_name=aws_region,
            )
            llama_prompt = (
                f"<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n{system_prompt}<|eot_id|>\n"
                f"<|start_header_id|>user<|end_header_id|>\n{user_prompt}<|eot_id|>\n"
                f"<|start_header_id|>assistant<|end_header_id|>\n"
            )
            body = json.dumps({
                "prompt": llama_prompt,
                "max_gen_len": 450,
                "temperature": 0.85,
            })
            resp = client.invoke_model(
                modelId=model_id,
                body=body,
                contentType="application/json",
                accept="application/json",
            )
            raw = json.loads(resp["body"].read())
            gen_text = raw.get("generation", "").strip()

            clean_str = gen_text.strip()
            start_idx = clean_str.find("{")
            end_idx = clean_str.rfind("}")
            if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                parsed = json.loads(clean_str[start_idx : end_idx + 1])
                for k, v in parsed.items():
                    if isinstance(v, str):
                        parsed[k] = strip_emojis(v).strip()
                return Response(parsed)
            return Response({"raw": strip_emojis(gen_text)})
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


FEED_RANKING_CACHE_KEY = "memory:feed_engagement_signals:v1"
FEED_RANKING_CACHE_TTL_SECONDS = 120
FEED_USER_MSG_WINDOW_DAYS = 30
FEED_LLM_WINDOW_DAYS = 14
FEED_PER_USER_MSG_CAP = 20
FEED_NEW_PERSONA_BOOST_HOURS = 168.0  # 7 days
FEED_GRAVITY_EXPONENT = 0.35
FEED_DIVERSITY_TOP_WINDOW = 10
FEED_DIVERSITY_MAX_PER_CREATOR = 2
_FEED_GUEST_IDENTIFIERS = {"", "guest", "anonymous"}


def _is_feed_guest_identifier(identifier: str) -> bool:
    norm = (identifier or "").strip().lower()
    return norm in _FEED_GUEST_IDENTIFIERS or norm.startswith("guest_")


def _get_feed_engagement_signals():
    """
    Computes and caches lightweight per-persona engagement and safety signals
    for the public discovery feed (TTL: 120s). Excludes creator self-activity
    and guests, caps per-user message volume to prevent single-user hijacking,
    counts returning users (>= 2 distinct active days in 30d), filters LLM
    metrics to successful requests only (14d), and deduplicates safety reports
    by reporter while ignoring dismissed reports.
    """
    from collections import defaultdict
    from datetime import timedelta
    from django.core.cache import cache
    from django.db.models import Count, F
    from django.db.models.functions import TruncDate
    from django.utils import timezone
    from .models import ContentReport, Persona, PersonaChatMessage, PersonaLike
    from response_generator.models import LLMRequestMetric

    cached = cache.get(FEED_RANKING_CACHE_KEY)
    if cached is not None:
        return cached

    now = timezone.now()
    current_tz = timezone.get_current_timezone()
    since_msgs = now - timedelta(days=FEED_USER_MSG_WINDOW_DAYS)
    since_llm = now - timedelta(days=FEED_LLM_WINDOW_DAYS)

    creator_by_pid = {
        str(pid): str(cid)
        for pid, cid in Persona.objects.filter(creator__isnull=False).values_list("id", "creator_id")
    }
    creator_id_set = set(creator_by_pid.values())

    def _is_creator(pid_str: str, uid_str: str) -> bool:
        return bool(uid_str) and creator_by_pid.get(pid_str) == uid_str

    # 1. Rolling 30d user messages grouped by (persona, user, day) so we can
    #    compute unique users, returning users (>= 2 distinct days), and
    #    per-user capped message volume without loading message text.
    per_persona_user_msgs = defaultdict(lambda: defaultdict(int))
    per_persona_user_days = defaultdict(lambda: defaultdict(int))
    for row in (
        PersonaChatMessage.objects.filter(
            sender="user",
            created_at__gte=since_msgs,
        )
        .exclude(persona_identifier="")
        .annotate(day=TruncDate("created_at", tzinfo=current_tz))
        .values("persona_identifier", "user_identifier", "day")
        .annotate(cnt=Count("id"))
    ):
        pid = str(row["persona_identifier"] or "").strip()
        uid = str(row["user_identifier"] or "").strip()
        if not pid or _is_feed_guest_identifier(uid) or _is_creator(pid, uid):
            continue
        per_persona_user_msgs[pid][uid] += int(row["cnt"] or 0)
        if row["day"] is not None:
            per_persona_user_days[pid][uid] += 1

    # 2. Rolling 14d successful LLM requests (covers cleared chats; ignores errors/retries)
    llm_success_capped = defaultdict(int)
    for row in (
        LLMRequestMetric.objects.filter(
            created_at__gte=since_llm,
            status="success",
        )
        .exclude(persona_identifier="")
        .values("persona_identifier", "user_identifier")
        .annotate(reqs=Count("id"))
    ):
        pid = str(row["persona_identifier"] or "").strip()
        uid = str(row["user_identifier"] or "").strip()
        if not pid or _is_creator(pid, uid):
            continue
        llm_success_capped[pid] += min(int(row["reqs"] or 0), FEED_PER_USER_MSG_CAP)

    # 3. Creator self-likes so creators cannot artificially boost their own cards
    creator_liked_ids = {
        str(pid)
        for pid in PersonaLike.objects.filter(
            persona__creator__isnull=False,
            user_id=F("persona__creator_id"),
        )
        .values_list("persona_id", flat=True)
        .distinct()
    }
    if creator_id_set:
        for row_pid, row_uid in PersonaLike.objects.filter(
            persona__creator__isnull=False,
            user__isnull=True,
            user_identifier__in=creator_id_set,
        ).values_list("persona_id", "user_identifier"):
            pid = str(row_pid)
            if _is_creator(pid, str(row_uid or "").strip()):
                creator_liked_ids.add(pid)

    # 4. Content reports deduplicated by reporter (dismissed reports ignored)
    pending_reporters = defaultdict(set)
    actioned_reporters = defaultdict(set)
    for row in (
        ContentReport.objects.filter(status__in=("pending", "reviewed", "actioned"))
        .exclude(persona_id="")
        .values("persona_id", "user_identifier", "reporter_email", "status", "id")
    ):
        pid = str(row["persona_id"] or "").strip()
        if not pid:
            continue
        reporter_key = (
            str(row["user_identifier"] or "").strip()
            or str(row["reporter_email"] or "").strip().lower()
            or f"report:{row['id']}"
        )
        if row["status"] == "actioned":
            actioned_reporters[pid].add(reporter_key)
        else:
            pending_reporters[pid].add(reporter_key)

    all_pids = (
        set(per_persona_user_msgs.keys())
        | set(llm_success_capped.keys())
        | creator_liked_ids
        | set(pending_reporters.keys())
        | set(actioned_reporters.keys())
    )
    signals = {}
    for pid in all_pids:
        user_msgs = per_persona_user_msgs.get(pid, {})
        user_days = per_persona_user_days.get(pid, {})
        signals[pid] = {
            "unique_users": len(user_msgs),
            "returning_users": sum(1 for d in user_days.values() if d >= 2),
            "capped_user_messages": sum(min(c, FEED_PER_USER_MSG_CAP) for c in user_msgs.values()),
            "llm_success_requests": llm_success_capped.get(pid, 0),
            "creator_liked": pid in creator_liked_ids,
            "pending_reporters": len(pending_reporters.get(pid, ())),
            "actioned_reporters": len(actioned_reporters.get(pid, ())),
        }

    cache.set(FEED_RANKING_CACHE_KEY, signals, FEED_RANKING_CACHE_TTL_SECONDS)
    return signals


def _rank_persona_ids_by_engagement(queryset):
    """
    Ranks personas using a blended, time-decayed engagement score:
      - unique users (30d, excl. creator & guests)
      - returning users (>= 2 distinct active days in 30d)
      - log-scaled capped user messages (30d) & successful LLM requests (14d)
      - log-scaled likes_count (excl. creator self-like) & gentle chats_count baseline
      - linear 7-day new-persona exploration boost + gentle age gravity
      - safety penalties for actioned/repeated non-dismissed ContentReports
      - creator diversity cap inside the top 10 engaged results

    Persona metadata (including likes_count, visibility, created_at) is always
    read live so new publishes and likes take effect immediately while heavy
    aggregate signals are cached for 120s.
    """
    import math
    from django.utils import timezone

    meta_rows = list(
        queryset.values(
            "id",
            "creator_id",
            "publisher_handle",
            "likes_count",
            "chats_count",
            "created_at",
        )
    )
    if not meta_rows:
        return []

    signals = _get_feed_engagement_signals()
    now = timezone.now()

    for row in meta_rows:
        pid_str = str(row["id"])
        sig = signals.get(pid_str)
        unique_users = sig["unique_users"] if sig else 0
        returning_users = sig["returning_users"] if sig else 0
        capped_msgs = sig["capped_user_messages"] if sig else 0
        llm_success = sig["llm_success_requests"] if sig else 0
        creator_liked = sig["creator_liked"] if sig else False
        pending_reporters = sig["pending_reporters"] if sig else 0
        actioned_reporters = sig["actioned_reporters"] if sig else 0

        raw_likes = max(0, int(row["likes_count"] or 0))
        effective_likes = max(0, raw_likes - (1 if creator_liked else 0))
        chats_count = max(0, int(row["chats_count"] or 0))

        engagement = (
            4.0 * unique_users
            + 6.0 * returning_users
            + 2.0 * math.log1p(capped_msgs)
            + 1.5 * math.log1p(llm_success)
            + 8.0 * math.log1p(effective_likes)
            + 0.5 * math.log1p(chats_count)
        )

        created_at = row["created_at"]
        if created_at is not None:
            age_hours = max(0.0, (now - created_at).total_seconds() / 3600.0)
            created_ts = created_at.timestamp()
        else:
            age_hours = 99999.0
            created_ts = 0.0

        new_boost = (
            3.0 * (1.0 - age_hours / FEED_NEW_PERSONA_BOOST_HOURS)
            if age_hours < FEED_NEW_PERSONA_BOOST_HOURS
            else 0.0
        )
        score = (engagement + new_boost) / ((age_hours + 24.0) ** FEED_GRAVITY_EXPONENT)

        if actioned_reporters >= 1:
            score *= 0.15
        elif pending_reporters >= 3:
            score *= 0.5
        elif pending_reporters == 2:
            score *= 0.75

        row["_score"] = score
        row["_created_ts"] = created_ts
        row["_is_penalized"] = actioned_reporters >= 1

    meta_rows.sort(key=lambda r: (r["_score"], r["_created_ts"]), reverse=True)

    # Soft creator diversity pass: cap any single creator in the top window
    # while never promoting zero-score or actioned-report personas ahead of
    # clean active ones.
    top_selected = []
    deferred = []
    penalized = []
    creator_counts = {}
    overflow_start = len(meta_rows)

    for idx, row in enumerate(meta_rows):
        if len(top_selected) >= FEED_DIVERSITY_TOP_WINDOW or row["_score"] <= 0.0:
            overflow_start = idx
            break
        if row["_is_penalized"]:
            penalized.append(row["id"])
            continue
        creator_key = (
            str(row["creator_id"])
            if row["creator_id"]
            else (row["publisher_handle"] or "").strip().lower()
        )
        if not creator_key or creator_counts.get(creator_key, 0) < FEED_DIVERSITY_MAX_PER_CREATOR:
            top_selected.append(row["id"])
            if creator_key:
                creator_counts[creator_key] = creator_counts.get(creator_key, 0) + 1
        else:
            deferred.append(row["id"])

    rest = [row["id"] for row in meta_rows[overflow_start:] if not row["_is_penalized"]]
    rest_penalized = [row["id"] for row in meta_rows[overflow_start:] if row["_is_penalized"]]
    return top_selected + deferred + rest + penalized + rest_penalized


class PersonaListCreateView(APIView):
    """
    Lists personas from PostgreSQL database (Neon) or creates a new Persona
    forged in Closi Studio. Supports pagination for high-performance home feed.
    Public discovery feed defaults to blended, time-decayed engagement & likes
    ranking. Supports ?sort=trending|popular|most_liked|newest.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from django.db.models import Prefetch
        from .models import Persona, PersonaTag
        from .serializers import PersonaSerializer

        scope = request.query_params.get("scope")
        creator_id = request.query_params.get("creator_id") or request.query_params.get("user_id")
        visibility = request.query_params.get("visibility")
        tag_slug = (request.query_params.get("tag") or "").strip().lower()
        sort_param = (request.query_params.get("sort") or "").strip().lower()

        active_persona_tags = Prefetch(
            "persona_tags",
            queryset=PersonaTag.objects.filter(tag__is_active=True).select_related("tag"),
        )
        queryset = Persona.objects.all()

        if creator_id:
            queryset = queryset.filter(creator_id=creator_id)
        elif scope == "my_personas":
            # If scope is my_personas and no creator_id passed, return empty or non-community
            queryset = queryset.filter(is_community=False)
        elif scope == "community":
            queryset = queryset.filter(is_community=True)

        if visibility in ["public", "private"]:
            queryset = queryset.filter(visibility=visibility)

        if tag_slug and tag_slug != "all":
            queryset = queryset.filter(
                persona_tags__tag__slug=tag_slug,
                persona_tags__tag__is_active=True,
            ).distinct()

        is_public_feed = visibility == "public" and not creator_id and scope != "my_personas"
        if sort_param in ("popular", "leaderboard", "trending", "for_you"):
            sort_mode = "trending"
        elif sort_param in ("most_liked", "likes", "top_liked"):
            sort_mode = "most_liked"
        elif sort_param in ("newest", "recent", "latest"):
            sort_mode = "newest"
        else:
            sort_mode = "trending" if is_public_feed else "newest"

        def _fetch_ordered_personas(id_slice):
            if not id_slice:
                return []
            fetched = {
                p.id: p
                for p in Persona.objects.select_related("creator")
                .prefetch_related(active_persona_tags)
                .filter(id__in=id_slice)
            }
            return [fetched[pid] for pid in id_slice if pid in fetched]

        def _get_ordered_qs():
            order_fields = (
                ("-likes_count", "-chats_count", "-created_at")
                if sort_mode == "most_liked"
                else ("-created_at",)
            )
            return (
                queryset.select_related("creator")
                .prefetch_related(active_persona_tags)
                .order_by(*order_fields)
            )

        page_param = request.query_params.get("page")
        if page_param is not None:
            try:
                page = max(1, int(page_param))
            except ValueError:
                page = 1
            try:
                page_size = max(1, min(50, int(request.query_params.get("page_size", 5))))
            except ValueError:
                page_size = 5

            start = (page - 1) * page_size
            end = start + page_size

            if sort_mode == "trending":
                ranked_ids = _rank_persona_ids_by_engagement(queryset)
                total_count = len(ranked_ids)
                items = _fetch_ordered_personas(ranked_ids[start:end])
            else:
                ordered_qs = _get_ordered_qs()
                total_count = ordered_qs.count()
                items = ordered_qs[start:end]

            serializer = PersonaSerializer(items, many=True)
            return Response({
                "results": serializer.data,
                "count": total_count,
                "page": page,
                "page_size": page_size,
                "has_more": end < total_count,
            }, status=status.HTTP_200_OK)

        if sort_mode == "trending":
            ranked_ids = _rank_persona_ids_by_engagement(queryset)
            items = _fetch_ordered_personas(ranked_ids)
        else:
            items = _get_ordered_qs()

        serializer = PersonaSerializer(items, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        from .models import Persona
        from .serializers import PersonaSerializer
        from django.contrib.auth import get_user_model

        User = get_user_model()
        data = request.data.copy()

        # Sanitize any invalid local device file URIs
        raw_image_url = data.get("image_url", "")
        if raw_image_url.startswith("file://") or raw_image_url.startswith("content://"):
            data["image_url"] = ""

        # If base64 payload provided without valid S3 url, upload to S3 directly
        image_b64 = data.get("image_base64")
        if image_b64 and not data.get("image_url"):
            try:
                import io, uuid, boto3, base64
                if ',' in image_b64:
                    image_b64 = image_b64.split(',', 1)[1]
                image_data = base64.b64decode(image_b64)
                file_stream = io.BytesIO(image_data)
                filename = f"bot_pictures/{uuid.uuid4().hex}.jpg"
                s3 = boto3.client(
                    's3',
                    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
                    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY'),
                    region_name=os.getenv('AWS_REGION', 'us-west-2')
                )
                bucket = os.getenv('AWS_S3_BUCKET_NAME', 'reeve-devpilot-downloads-309490998255')
                s3.upload_fileobj(file_stream, bucket, filename, ExtraArgs={'ContentType': 'image/jpeg'})
                region = os.getenv('AWS_REGION', 'us-west-2')
                data['image_url'] = f"https://{bucket}.s3.{region}.amazonaws.com/{filename}"
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"S3 persona image upload failed: {e}")

        user_id = data.get("user_id") or data.get("creator_id")
        creator = None
        if user_id:
            creator = User.objects.filter(id=str(user_id)).first()
        if not creator and request.user and request.user.is_authenticated:
            creator = request.user

        serializer = PersonaSerializer(data=data)
        if serializer.is_valid():
            persona = serializer.save(creator=creator)
            updated_fields = []
            if creator:
                if not creator.username:
                    creator.save(update_fields=["username"])
                canonical_handle = f"@{creator.username}"
                if persona.publisher_handle != canonical_handle:
                    persona.publisher_handle = canonical_handle
                    updated_fields.append("publisher_handle")
                email_local = creator.email.split("@")[0] if creator.email else ""
                if (
                    not persona.publisher_name
                    or (
                        email_local
                        and persona.publisher_name.strip().lower() == email_local.lower()
                        and (creator.name or "").strip().lower() != email_local.lower()
                    )
                ):
                    persona.publisher_name = creator.name or canonical_handle
                    updated_fields.append("publisher_name")
                if not persona.publisher_avatar and creator.picture:
                    persona.publisher_avatar = creator.picture
                    updated_fields.append("publisher_avatar")
            elif not persona.publisher_handle:
                persona.publisher_handle = "@creator"
                updated_fields.append("publisher_handle")
            if persona.visibility == "public" and not persona.is_community:
                persona.is_community = True
                updated_fields.append("is_community")
            if updated_fields:
                persona.save(update_fields=updated_fields)
            try:
                from .tag_service import assign_tags_to_persona
                assign_tags_to_persona(persona)
            except Exception as exc:
                logger.warning("Auto-tagging failed on create for persona id=%s: %s", persona.id, exc)
            return Response(PersonaSerializer(persona).data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class PersonaTagListView(APIView):
    """
    Lists active canonical Tags sorted by public persona count for home feed discovery chips.
    Private-only tags are hidden from default public chips so users never tap an empty filter.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from django.db.models import Case, Count, IntegerField, Q, Value, When
        from .models import Tag

        pinned_order = Case(
            When(slug="romance", then=Value(0)),
            When(slug="boyfriend", then=Value(1)),
            When(slug="mafia", then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
        scope = (request.query_params.get("scope") or "public").strip().lower()
        if scope == "all":
            tags = (
                Tag.objects.filter(is_active=True)
                .annotate(
                    count=Count("tagged_personas__persona", distinct=True),
                    sort_priority=pinned_order,
                )
                .order_by("sort_priority", "-count", "label")
            )
        else:
            tags = (
                Tag.objects.filter(is_active=True)
                .annotate(
                    count=Count(
                        "tagged_personas__persona",
                        filter=Q(tagged_personas__persona__visibility="public"),
                        distinct=True,
                    ),
                    sort_priority=pinned_order,
                )
                .filter(count__gt=0)
                .order_by("sort_priority", "-count", "label")
            )
        return Response(
            {
                "results": [
                    {
                        "id": str(tag.id),
                        "slug": tag.slug,
                        "name": tag.label,
                        "category": tag.category,
                        "count": tag.count,
                    }
                    for tag in tags
                ]
            },
            status=status.HTTP_200_OK,
        )


class PersonaLikeToggleView(APIView):
    """
    Toggles a like on a persona card in the home feed.
    Connects the user ID who liked to the persona and the persona's poster ID.
    Always maintains authoritative database-synced count.
    """
    permission_classes = [AllowAny]

    def post(self, request, persona_id):
        from .models import Persona, PersonaLike
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            persona = Persona.objects.select_related("creator").get(id=persona_id)
        except Persona.DoesNotExist:
            return Response({"error": "Persona not found"}, status=status.HTTP_404_NOT_FOUND)

        user_id = request.data.get("user_id")
        user_obj = None
        if user_id:
            user_obj = User.objects.filter(id=str(user_id)).first()
        if not user_obj and request.user and request.user.is_authenticated:
            user_obj = request.user
            user_id = str(user_obj.id)
        if not user_id:
            client_ip = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR") or "client"
            user_id = f"guest_{client_ip}"
        user_id = str(user_id)

        # Persona poster information (user who created/posted the persona)
        poster_obj = persona.creator
        poster_id = str(persona.creator_id or persona.publisher_handle or "")

        existing = PersonaLike.objects.filter(persona=persona, user_identifier=user_id).first()
        if existing:
            existing.delete()
            liked = False
        else:
            PersonaLike.objects.create(
                persona=persona,
                user=user_obj,
                user_identifier=user_id,
                poster=poster_obj,
                poster_identifier=poster_id,
            )
            liked = True

        # Compute accurate count from database
        persona.likes_count = PersonaLike.objects.filter(persona=persona).count()
        persona.save(update_fields=["likes_count"])

        return Response({
            "liked": liked,
            "likes_count": persona.likes_count,
            "persona_id": str(persona.id),
            "user_id": user_id,
            "poster_id": poster_id,
            "persona_name": persona.name,
        }, status=status.HTTP_200_OK)


class PublisherFollowToggleView(APIView):
    """
    Toggles follow / unfollow for a persona creator / publisher associated with user ID.
    """
    permission_classes = [AllowAny]

    def post(self, request, handle):
        from .models import PublisherFollow

        clean_handle = handle.strip()
        normalized_handle = f"@{clean_handle.lstrip('@')}"
        bare_handle = clean_handle.lstrip("@")
        user_id = request.data.get("user_id")
        if request.user and request.user.is_authenticated:
            user_id = str(request.user.id)
        if not user_id:
            client_ip = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR") or "client"
            user_id = f"guest_{client_ip}"
        user_id = str(user_id)

        existing = PublisherFollow.objects.filter(
            publisher_handle__in=[clean_handle, normalized_handle, bare_handle],
            user_identifier=user_id
        ).first()

        if existing:
            existing.delete()
            following = False
        else:
            PublisherFollow.objects.create(publisher_handle=normalized_handle, user_identifier=user_id)
            following = True

        followers_count = PublisherFollow.objects.filter(
            publisher_handle__in=[clean_handle, normalized_handle, bare_handle]
        ).count()

        return Response({
            "following": following,
            "followers_count": followers_count,
            "handle": normalized_handle,
            "user_id": user_id,
        }, status=status.HTTP_200_OK)


class UserInteractionsView(APIView):
    """
    Returns lists of liked persona IDs and followed publisher handles for a user.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from .models import PersonaLike, PublisherFollow

        user_id = request.query_params.get("user_id")
        if not user_id and request.user and request.user.is_authenticated:
            user_id = str(request.user.id)
        if not user_id:
            return Response({"liked_ids": [], "followed_handles": []}, status=status.HTTP_200_OK)

        user_id = str(user_id)
        liked_ids = list(PersonaLike.objects.filter(user_identifier=user_id).values_list("persona_id", flat=True))
        followed = list(PublisherFollow.objects.filter(user_identifier=user_id).values_list("publisher_handle", flat=True))

        followed_handles = []
        for h in followed:
            norm = f"@{h.lstrip('@')}"
            bare = h.lstrip("@")
            if norm not in followed_handles:
                followed_handles.append(norm)
            if bare not in followed_handles:
                followed_handles.append(bare)

        return Response({
            "liked_ids": [str(lid) for lid in liked_ids],
            "followed_handles": followed_handles,
        }, status=status.HTTP_200_OK)


class PublisherProfileView(APIView):
    """
    Returns publisher profile details including real profile picture,
    name, handle, follower counts, and all public personas published by them.
    """
    permission_classes = [AllowAny]

    def get(self, request, identifier):
        from .models import Persona, PublisherFollow
        from .serializers import PersonaSerializer
        from django.contrib.auth import get_user_model

        User = get_user_model()
        clean = identifier.strip()
        bare = clean.lstrip("@")
        user = User.objects.filter(id=clean).first()
        if not user and bare:
            user = User.objects.filter(username__iexact=bare).first()

        sample_persona = None
        if not user:
            sample_persona = Persona.objects.select_related("creator").filter(publisher_handle__iexact=clean).first()
            if not sample_persona and bare:
                sample_persona = Persona.objects.select_related("creator").filter(publisher_handle__iexact=f"@{bare}").first()
            if sample_persona and sample_persona.creator:
                user = sample_persona.creator

        if user:
            if not user.username:
                user.save(update_fields=["username"])
            publisher_handle = f"@{user.username}"
            publisher_name = user.name or publisher_handle
            publisher_avatar = user.picture or ""
            personas = Persona.objects.select_related("creator").filter(creator=user, visibility="public")
        else:
            publisher_handle = (
                sample_persona.publisher_handle
                if sample_persona and sample_persona.publisher_handle
                else (clean if clean.startswith("@") else f"@{bare}")
            )
            publisher_name = (
                sample_persona.publisher_name
                if sample_persona and sample_persona.publisher_name
                else (bare.capitalize() or "Creator")
            )
            publisher_avatar = sample_persona.publisher_avatar if sample_persona and sample_persona.publisher_avatar else ""
            personas = Persona.objects.select_related("creator").filter(publisher_handle__iexact=publisher_handle, visibility="public")

        followers_count = PublisherFollow.objects.filter(
            publisher_handle__in=[publisher_handle, publisher_handle.lstrip("@"), f"@{publisher_handle.lstrip('@')}"]
        ).count()
        current_user_id = request.query_params.get("user_id") or (str(request.user.id) if request.user and request.user.is_authenticated else "guest")
        is_following = PublisherFollow.objects.filter(
            publisher_handle__in=[publisher_handle, publisher_handle.lstrip("@"), f"@{publisher_handle.lstrip('@')}"],
            user_identifier=str(current_user_id)
        ).exists()

        serializer = PersonaSerializer(personas, many=True)
        return Response({
            "name": publisher_name,
            "handle": publisher_handle,
            "avatar": publisher_avatar,
            "followers_count": followers_count,
            "personas_count": personas.count(),
            "is_following": is_following,
            "personas": serializer.data,
        }, status=status.HTTP_200_OK)


class PersonaDetailView(APIView):
    """
    Retrieves, updates, or deletes a single persona from the database.
    When memory_prompt or greeting is edited, the updated memory is stored into Reeve.
    If a public/community persona is edited by a user other than the original creator,
    edits are stored per-user in UserPersonaCustomization so they NEVER overwrite
    the public persona for everyone else.
    """
    permission_classes = [AllowAny]

    def get(self, request, persona_id):
        from .models import Persona, UserPersonaCustomization
        from .serializers import PersonaSerializer

        try:
            persona = Persona.objects.select_related("creator").get(id=persona_id)
        except Persona.DoesNotExist:
            return Response({"error": "Persona not found"}, status=status.HTTP_404_NOT_FOUND)

        data = PersonaSerializer(persona).data
        user_id = request.query_params.get("user_id") or (str(request.user.id) if (request.user and request.user.is_authenticated) else None)
        if user_id:
            custom = UserPersonaCustomization.objects.filter(
                user_identifier=str(user_id),
                persona_identifier=str(persona.id),
            ).first()
            if custom:
                if custom.custom_greeting:
                    data["greeting"] = custom.custom_greeting
                if custom.custom_memory_prompt:
                    data["memory_prompt"] = custom.custom_memory_prompt
                if custom.custom_name:
                    data["name"] = custom.custom_name
                if custom.custom_tagline:
                    data["tagline"] = custom.custom_tagline
                data["is_customized_by_user"] = True

        return Response(data, status=status.HTTP_200_OK)

    def patch(self, request, persona_id):
        from .models import Persona, UserPersonaCustomization
        from .serializers import PersonaSerializer
        from .reeve_service import store_memory_for_user

        try:
            persona = Persona.objects.select_related("creator").get(id=persona_id)
        except Persona.DoesNotExist:
            return Response({"error": "Persona not found"}, status=status.HTTP_404_NOT_FOUND)

        user_id = (
            str(request.user.id)
            if (request.user and request.user.is_authenticated)
            else (request.data.get("user_id") or request.query_params.get("user_id") or "").strip()
        )
        is_creator = False
        if user_id:
            if persona.creator and str(persona.creator.id) == str(user_id):
                is_creator = True
            elif getattr(persona, "creator_id", None) and str(persona.creator_id) == str(user_id):
                is_creator = True
            elif persona.creator is None:
                # If persona creator was not recorded on creation, treat user as owner
                is_creator = True

        is_public_or_community = bool(persona.is_community or persona.visibility == "public")
        is_public_edit = bool(request.data.get("is_public_edit"))

        # ---------------------------------------------------------------------
        # CASE 1: Explicit edit of the CANONICAL PUBLIC version by the owner
        # This updates the public Persona record in PostgreSQL visible to all users.
        # ---------------------------------------------------------------------
        if is_public_edit:
            if not is_creator and not (request.user and request.user.is_staff):
                return Response(
                    {"error": "Unauthorized: Only the persona creator can edit the public version."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            patch_data = request.data.copy()
            if persona.creator:
                patch_data.pop("publisher_handle", None)
            raw_image_url = str(patch_data.get("image_url") or "")
            if raw_image_url.startswith("file://") or raw_image_url.startswith("content://"):
                patch_data.pop("image_url", None)
            prev_name = persona.name
            prev_tagline = persona.tagline
            prev_memory_prompt = persona.memory_prompt
            prev_greeting = persona.greeting
            explicit_initial_stage = "initial_conflict_stage" in patch_data
            serializer = PersonaSerializer(persona, data=patch_data, partial=True)
            if serializer.is_valid():
                updated_persona = serializer.save()
                update_extra_fields = []
                if updated_persona.creator and updated_persona.creator.username:
                    canonical_handle = f"@{updated_persona.creator.username}"
                    if updated_persona.publisher_handle != canonical_handle:
                        updated_persona.publisher_handle = canonical_handle
                        update_extra_fields.append("publisher_handle")
                if (
                    not explicit_initial_stage
                    and (
                        updated_persona.memory_prompt != prev_memory_prompt
                        or updated_persona.greeting != prev_greeting
                    )
                ):
                    updated_persona.initial_conflict_stage = None
                    update_extra_fields.append("initial_conflict_stage")
                if update_extra_fields:
                    updated_persona.save(update_fields=update_extra_fields)

                if (
                    updated_persona.name != prev_name
                    or updated_persona.tagline != prev_tagline
                    or updated_persona.memory_prompt != prev_memory_prompt
                    or updated_persona.greeting != prev_greeting
                ):
                    try:
                        from .tag_service import assign_tags_to_persona
                        assign_tags_to_persona(updated_persona)
                    except Exception as exc:
                        logger.warning("Auto-tagging failed on public patch for persona id=%s: %s", updated_persona.id, exc)

                memory_prompt = request.data.get("memory_prompt")
                greeting = request.data.get("greeting")
                if memory_prompt or greeting:
                    clean_user_id = str(user_id or "creator").strip().replace(":", "_").replace("/", "_")
                    clean_persona_id = str(persona.id).strip().replace(":", "_").replace("/", "_")
                    namespace = f"usr_{clean_user_id}_persona_{clean_persona_id}"
                    user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or request.query_params.get("user_key") or "").strip() or None
                    try:
                        summary_text = (
                            f"Persona Profile for {updated_persona.name}: "
                            f"Backstory & Memory: {updated_persona.memory_prompt}. "
                            f"First message script: {updated_persona.greeting}"
                        )
                        store_memory_for_user(summary_text, namespace, user_key=user_key)
                    except Exception:
                        pass

                logger.info("Updated canonical public Persona id=%s by owner user=%s", persona.id, user_id)
                return Response(PersonaSerializer(updated_persona).data, status=status.HTTP_200_OK)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # ---------------------------------------------------------------------
        # CASE 2: Persona is public/community and user is NOT original creator,
        # isolate the edit strictly to THIS user using UserPersonaCustomization.
        # DO NOT modify the global Persona record for other users!
        # ---------------------------------------------------------------------
        if is_public_or_community and not is_creator:
            clean_user_id = str(user_id or "guest").strip().replace(":", "_").replace("/", "_")
            clean_persona_id = str(persona.id).strip().replace(":", "_").replace("/", "_")
            namespace = f"usr_{clean_user_id}_persona_{clean_persona_id}"
            user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or request.query_params.get("user_key") or "").strip() or None

            custom, _ = UserPersonaCustomization.objects.get_or_create(
                user_identifier=str(user_id or "guest"),
                persona_identifier=str(persona.id),
            )
            if "greeting" in request.data:
                custom.custom_greeting = (request.data.get("greeting") or "").strip()
            if "memory_prompt" in request.data:
                custom.custom_memory_prompt = (request.data.get("memory_prompt") or "").strip()
            if "name" in request.data:
                custom.custom_name = (request.data.get("name") or "").strip()
            if "tagline" in request.data:
                custom.custom_tagline = (request.data.get("tagline") or "").strip()
            custom.save()

            eff_name = custom.custom_name or persona.name
            eff_memory = custom.custom_memory_prompt or persona.memory_prompt
            eff_greeting = custom.custom_greeting or persona.greeting

            # Ingest updated memory into Reeve for THIS user's private namespace
            try:
                summary_text = (
                    f"Persona Profile for {eff_name}: "
                    f"Backstory & Memory: {eff_memory}. "
                    f"First message script: {eff_greeting}"
                )
                store_memory_for_user(summary_text, namespace, user_key=user_key)
            except Exception as exc:
                logger.warning("Could not sync Reeve memory for customized persona: %s", exc)

            resp_data = PersonaSerializer(persona).data
            if custom.custom_greeting:
                resp_data["greeting"] = custom.custom_greeting
            if custom.custom_memory_prompt:
                resp_data["memory_prompt"] = custom.custom_memory_prompt
            if custom.custom_name:
                resp_data["name"] = custom.custom_name
            if custom.custom_tagline:
                resp_data["tagline"] = custom.custom_tagline
            resp_data["is_customized_by_user"] = True

            logger.info("Saved user-isolated persona customization for user=%s persona=%s", user_id, persona.id)
            return Response(resp_data, status=status.HTTP_200_OK)

        # ---------------------------------------------------------------------
        # CASE 3: Creator editing their own private persona -> updates base Persona record
        # ---------------------------------------------------------------------
        patch_data = request.data.copy()
        if persona.creator:
            patch_data.pop("publisher_handle", None)
        raw_image_url = str(patch_data.get("image_url") or "")
        if raw_image_url.startswith("file://") or raw_image_url.startswith("content://"):
            patch_data.pop("image_url", None)
        prev_name = persona.name
        prev_tagline = persona.tagline
        prev_memory_prompt = persona.memory_prompt
        prev_greeting = persona.greeting
        explicit_initial_stage = "initial_conflict_stage" in patch_data
        serializer = PersonaSerializer(persona, data=patch_data, partial=True)
        if serializer.is_valid():
            updated_persona = serializer.save()
            update_extra_fields = []
            if updated_persona.creator and updated_persona.creator.username:
                canonical_handle = f"@{updated_persona.creator.username}"
                if updated_persona.publisher_handle != canonical_handle:
                    updated_persona.publisher_handle = canonical_handle
                    update_extra_fields.append("publisher_handle")
            if (
                not explicit_initial_stage
                and (
                    updated_persona.memory_prompt != prev_memory_prompt
                    or updated_persona.greeting != prev_greeting
                )
            ):
                updated_persona.initial_conflict_stage = None
                update_extra_fields.append("initial_conflict_stage")
            if update_extra_fields:
                updated_persona.save(update_fields=update_extra_fields)

            if (
                updated_persona.name != prev_name
                or updated_persona.tagline != prev_tagline
                or updated_persona.memory_prompt != prev_memory_prompt
                or updated_persona.greeting != prev_greeting
            ):
                try:
                    from .tag_service import assign_tags_to_persona
                    assign_tags_to_persona(updated_persona)
                except Exception as exc:
                    logger.warning("Auto-tagging failed on private patch for persona id=%s: %s", updated_persona.id, exc)

            memory_prompt = request.data.get("memory_prompt")
            greeting = request.data.get("greeting")
            if memory_prompt or greeting:
                clean_user_id = str(user_id or "guest").strip().replace(":", "_").replace("/", "_")
                clean_persona_id = str(persona.id).strip().replace(":", "_").replace("/", "_")
                namespace = f"usr_{clean_user_id}_persona_{clean_persona_id}"
                user_key = (request.headers.get("X-Memory-User-Key") or request.data.get("user_key") or request.query_params.get("user_key") or "").strip() or None
                try:
                    summary_text = (
                        f"Persona Profile for {updated_persona.name}: "
                        f"Backstory & Memory: {updated_persona.memory_prompt}. "
                        f"First message script: {updated_persona.greeting}"
                    )
                    store_memory_for_user(summary_text, namespace, user_key=user_key)
                except Exception as exc:
                    pass

            return Response(PersonaSerializer(updated_persona).data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def put(self, request, persona_id):
        return self.patch(request, persona_id)

    def delete(self, request, persona_id):
        from .models import Persona

        try:
            persona = Persona.objects.get(id=persona_id)
            persona.delete()
            return Response({"message": "Persona deleted successfully"}, status=status.HTTP_200_OK)
        except Persona.DoesNotExist:
            return Response({"error": "Persona not found"}, status=status.HTTP_404_NOT_FOUND)


class MemoryKeyBackupView(APIView):
    """
    Zero-Knowledge Encrypted Key Backup endpoint.
    The server stores ONLY the encrypted blob, salt, and nonce.
    It NEVER receives or stores the plaintext 256-bit key or the user's 12-word recovery phrase.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        user_identifier = (
            str(request.user.id)
            if (request.user and request.user.is_authenticated)
            else (request.query_params.get("user_id") or request.headers.get("X-User-Id", "")).strip()
        )
        if not user_identifier:
            return Response({"error": "User identifier required"}, status=status.HTTP_400_BAD_REQUEST)

        from .models import UserMemoryKeyBackup
        backup = UserMemoryKeyBackup.objects.filter(user_identifier=user_identifier).first()
        if not backup:
            return Response({"has_backup": False}, status=status.HTTP_200_OK)

        return Response({
            "has_backup": True,
            "encrypted_blob": backup.encrypted_blob,
            "salt": backup.salt,
            "nonce": backup.nonce,
            "updated_at": backup.updated_at.isoformat(),
        }, status=status.HTTP_200_OK)

    def post(self, request):
        user_identifier = (
            str(request.user.id)
            if (request.user and request.user.is_authenticated)
            else (request.data.get("user_id") or request.headers.get("X-User-Id", "")).strip()
        )
        if not user_identifier:
            return Response({"error": "User identifier required"}, status=status.HTTP_400_BAD_REQUEST)

        encrypted_blob = request.data.get("encrypted_blob", "").strip()
        salt = request.data.get("salt", "").strip()
        nonce = request.data.get("nonce", "").strip()

        if not encrypted_blob or not salt or not nonce:
            return Response(
                {"error": "encrypted_blob, salt, and nonce are all required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_obj = request.user if (request.user and request.user.is_authenticated) else None
        if not user_obj and user_identifier != "guest":
            try:
                from authentication.models import User
                user_obj = User.objects.filter(id=user_identifier).first()
            except Exception:
                pass

        from .models import UserMemoryKeyBackup
        backup, created = UserMemoryKeyBackup.objects.update_or_create(
            user_identifier=user_identifier,
            defaults={
                "user": user_obj,
                "encrypted_blob": encrypted_blob,
                "salt": salt,
                "nonce": nonce,
            },
        )
        return Response({
            "success": True,
            "message": "Zero-knowledge memory key backup saved securely.",
            "updated_at": backup.updated_at.isoformat(),
        }, status=status.HTTP_200_OK)


class UserConversationsListView(APIView):
    """
    Returns list of all active conversations for the authenticated user (or specified user_id).
    Each entry includes:
    - persona: PersonaItem representation
    - last_message: { id, sender, text (decrypted), created_at }
    Sorted by last_message.created_at descending.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        user_id = (
            str(request.user.id)
            if (request.user and request.user.is_authenticated)
            else (request.query_params.get("user_id") or request.headers.get("X-User-Id") or "").strip()
        )
        user_key = (request.headers.get("X-Memory-User-Key") or request.query_params.get("user_key") or "").strip() or None

        if not user_id:
            return Response(
                {"conversations": [], "page": 1, "page_size": 20, "has_more": False},
                status=status.HTTP_200_OK,
            )

        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except (TypeError, ValueError):
            page = 1

        has_pagination_params = (
            "page" in request.query_params or "page_size" in request.query_params
        )
        default_page_size = 20 if has_pagination_params else 50
        try:
            page_size = min(100, max(1, int(request.query_params.get("page_size", default_page_size))))
        except (TypeError, ValueError):
            page_size = default_page_size

        offset = (page - 1) * page_size

        import uuid
        from django.db import connection
        from django.db.models import Max, Q
        from .models import PersonaChatMessage, Persona, UserPersonaCustomization
        from .crypto import decrypt_chat_message

        # Fetch only the requested page's (persona_identifier, max_created_at) pairs first
        # (+1 row to detect has_more without a separate COUNT query).
        page_rows = list(
            PersonaChatMessage.objects.filter(user_identifier=user_id)
            .values("persona_identifier")
            .annotate(max_created_at=Max("created_at"))
            .order_by("-max_created_at")[offset : offset + page_size + 1]
        )
        has_more = len(page_rows) > page_size
        page_rows = page_rows[:page_size]

        if not page_rows:
            return Response(
                {
                    "conversations": [],
                    "page": page,
                    "page_size": page_size,
                    "has_more": False,
                },
                status=status.HTTP_200_OK,
            )

        page_pids = [row["persona_identifier"] for row in page_rows if row.get("persona_identifier")]
        if not page_pids:
            return Response(
                {
                    "conversations": [],
                    "page": page,
                    "page_size": page_size,
                    "has_more": False,
                },
                status=status.HTTP_200_OK,
            )

        # Fetch the latest message for ONLY the page_pids in 1 query.
        if connection.vendor == "postgresql":
            msg_by_pid = {
                msg.persona_identifier: msg
                for msg in PersonaChatMessage.objects.filter(
                    user_identifier=user_id,
                    persona_identifier__in=page_pids,
                )
                .select_related("persona__creator")
                .order_by("persona_identifier", "-created_at")
                .distinct("persona_identifier")
            }
        else:
            pair_filter = Q()
            for row in page_rows:
                pid = row.get("persona_identifier")
                ts = row.get("max_created_at")
                if pid and ts:
                    pair_filter |= Q(persona_identifier=pid, created_at=ts)

            msg_by_pid = {}
            if pair_filter:
                candidates = (
                    PersonaChatMessage.objects.filter(user_identifier=user_id)
                    .filter(pair_filter)
                    .select_related("persona__creator")
                    .order_by("-created_at")
                )
                for msg in candidates:
                    if msg.persona_identifier and msg.persona_identifier not in msg_by_pid:
                        msg_by_pid[msg.persona_identifier] = msg

        latest_messages = [msg_by_pid[pid] for pid in page_pids if pid in msg_by_pid]
        if not latest_messages:
            return Response(
                {
                    "conversations": [],
                    "page": page,
                    "page_size": page_size,
                    "has_more": has_more,
                },
                status=status.HTTP_200_OK,
            )

        # Batch-load any Persona records where the FK wasn't populated on the message
        missing_persona_uuids = []
        all_persona_ids = []
        for msg in latest_messages:
            pid = msg.persona_identifier
            if not pid:
                continue
            all_persona_ids.append(str(pid))
            if msg.persona is None:
                try:
                    missing_persona_uuids.append(uuid.UUID(str(pid)))
                except (ValueError, TypeError):
                    pass

        fallback_personas = (
            Persona.objects.select_related("creator").in_bulk(missing_persona_uuids)
            if missing_persona_uuids
            else {}
        )
        customizations_by_pid = {
            str(c.persona_identifier): c
            for c in UserPersonaCustomization.objects.filter(
                user_identifier=user_id,
                persona_identifier__in=all_persona_ids,
            )
        } if all_persona_ids else {}

        conversations = []
        for latest_msg in latest_messages:
            persona_id = latest_msg.persona_identifier
            if not persona_id:
                continue

            decrypted_text = decrypt_chat_message(
                latest_msg.text,
                user_id=str(user_id),
                client_key=user_key,
            )

            persona_obj = latest_msg.persona
            if persona_obj is None:
                try:
                    persona_obj = fallback_personas.get(uuid.UUID(str(persona_id)))
                except (ValueError, TypeError):
                    persona_obj = None

            custom = customizations_by_pid.get(str(persona_id))

            if persona_obj:
                persona_data = {
                    "id": str(persona_obj.id),
                    "name": (custom.custom_name if custom and custom.custom_name else persona_obj.name),
                    "tagline": (custom.custom_tagline if custom and custom.custom_tagline else persona_obj.tagline) or "",
                    "age": persona_obj.age or 21,
                    "border_color": persona_obj.border_color or "#F43F5E",
                    "image_url": persona_obj.image_url or "",
                    "greeting": (custom.custom_greeting if custom and custom.custom_greeting else persona_obj.greeting) or "",
                    "memory_prompt": (custom.custom_memory_prompt if custom and custom.custom_memory_prompt else persona_obj.memory_prompt) or "",
                    "visibility": persona_obj.visibility,
                    "is_community": persona_obj.is_community,
                    "publisher_name": (persona_obj.creator.name if persona_obj.creator and persona_obj.creator.name else persona_obj.publisher_name) or "Closi Creator",
                    "publisher_handle": (f"@{persona_obj.creator.username}" if persona_obj.creator and persona_obj.creator.username else persona_obj.publisher_handle) or "@creator",
                    "publisher_avatar": (persona_obj.creator.picture if persona_obj.creator and persona_obj.creator.picture else persona_obj.publisher_avatar) or "",
                    "likes_count": persona_obj.likes_count,
                    "chats_count": persona_obj.chats_count,
                    "created_at": persona_obj.created_at.isoformat() if persona_obj.created_at else "",
                    "updated_at": persona_obj.updated_at.isoformat() if persona_obj.updated_at else "",
                }
            else:
                persona_data = {
                    "id": str(persona_id),
                    "name": (custom.custom_name if custom and custom.custom_name else "Companion"),
                    "tagline": (custom.custom_tagline if custom and custom.custom_tagline else ""),
                    "age": 21,
                    "border_color": "#F43F5E",
                    "image_url": "",
                    "greeting": (custom.custom_greeting if custom and custom.custom_greeting else ""),
                    "memory_prompt": (custom.custom_memory_prompt if custom and custom.custom_memory_prompt else ""),
                    "visibility": "private",
                    "is_community": False,
                    "publisher_name": "Closi Creator",
                    "publisher_handle": "@creator",
                    "publisher_avatar": "",
                    "likes_count": 0,
                    "chats_count": 0,
                    "created_at": "",
                    "updated_at": "",
                }

            conversations.append({
                "persona": persona_data,
                "last_message": {
                    "id": str(latest_msg.id),
                    "sender": latest_msg.sender,
                    "text": decrypted_text,
                    "created_at": latest_msg.created_at.isoformat() if latest_msg.created_at else "",
                },
            })

        return Response(
            {
                "conversations": conversations,
                "page": page,
                "page_size": page_size,
                "has_more": has_more,
            },
            status=status.HTTP_200_OK,
        )


class ContentReportView(APIView):
    """
    In-app reporting endpoint for AI-generated messages and personas.
    Complies with Google Play Store AI-Generated Content Policy.
    Allows users to report offensive, harmful, or inappropriate content directly.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def post(self, request):
        from .models import ContentReport
        from django.contrib.auth import get_user_model

        User = get_user_model()
        data = request.data or {}

        reason = (data.get("reason") or "").strip()
        if not reason:
            return Response(
                {"success": False, "error": "A report reason is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        content_type = (data.get("content_type") or "message").strip().lower()
        if content_type not in ("message", "persona"):
            content_type = "message"

        content_id = str(data.get("content_id") or "").strip()
        persona_id = str(data.get("persona_id") or "").strip()
        persona_name = str(data.get("persona_name") or "").strip()[:120]
        reported_text = str(data.get("reported_text") or "").strip()
        details = str(data.get("details") or "").strip()
        user_id = str(data.get("user_id") or "").strip()

        user = None
        user_email = (data.get("reporter_email") or "").strip().lower()
        user_name = ""
        if request.user and request.user.is_authenticated:
            user = request.user
            user_id = str(user.id)
            user_email = user.email or user_email
            user_name = user.name or ""
        elif user_id:
            user = User.objects.filter(id=user_id).first()
            if user:
                user_email = user.email or user_email
                user_name = user.name or ""

        report = ContentReport.objects.create(
            user=user,
            user_identifier=user_id,
            reporter_email=user_email,
            content_type=content_type,
            content_id=content_id,
            persona_id=persona_id,
            persona_name=persona_name,
            reported_text=reported_text,
            reason=reason,
            details=details,
            status="pending",
        )
        from django.core.cache import cache
        cache.delete(FEED_RANKING_CACHE_KEY)

        email_dispatched = False
        if user_email:
            try:
                from authentication.email_service import send_report_acknowledgment_email
                email_dispatched = send_report_acknowledgment_email(
                    to_email=user_email,
                    name=user_name,
                    report_id=str(report.id),
                    content_type=content_type,
                    persona_name=persona_name,
                    reason=reason,
                    details=details,
                )
            except Exception as e:
                logger.warning("Failed to dispatch report acknowledgment email: %s", e)

        logger.info(
            "In-app content report created: id=%s type=%s reason=%s persona=%s user=%s email=%s email_sent=%s",
            report.id,
            content_type,
            reason,
            persona_name,
            user_id,
            user_email,
            email_dispatched,
        )

        return Response(
            {
                "success": True,
                "message": "Report received. Thank you for keeping our community safe.",
                "report_id": str(report.id),
                "email_sent": email_dispatched,
            },
            status=status.HTTP_201_CREATED,
        )


def _resolve_style_user_id(request) -> str:
    if request.user and request.user.is_authenticated:
        return str(request.user.id)
    return str(
        request.data.get("user_id")
        or request.query_params.get("user_id")
        or ""
    ).strip()


def _serialize_custom_style(style) -> dict:
    return {
        "id": str(style.id),
        "name": style.name,
        "description": style.description,
        "instruction": style.instruction,
        "created_at": style.created_at.isoformat() if style.created_at else None,
        "updated_at": style.updated_at.isoformat() if style.updated_at else None,
    }


class ResponseStylesView(APIView):
    """
    Returns built-in presets, the user's custom styles ("Your Styles"),
    and the currently locked response style for the requested persona chat.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        from .models import PersonaRelationshipState, UserResponseStyle

        persona_id = (request.query_params.get("persona_id") or "").strip()
        user_id = _resolve_style_user_id(request)

        custom_styles = []
        if user_id:
            custom_styles = [
                _serialize_custom_style(s)
                for s in UserResponseStyle.objects.filter(user_identifier=user_id).order_by("-updated_at")
            ]

        active_style = {
            "style": "unspecified",
            "custom_style_id": None,
            "custom_style_name": "",
        }
        if user_id and persona_id:
            rel_state = PersonaRelationshipState.objects.select_related("custom_response_style").filter(
                user_identifier=user_id,
                persona_identifier=persona_id,
            ).first()
            if rel_state:
                stored_style = (rel_state.response_style or "unspecified").strip().lower()
                custom_obj = rel_state.custom_response_style
                if stored_style == "custom" and custom_obj is None:
                    stored_style = "unspecified"
                elif stored_style not in VALID_RESPONSE_STYLE_SLUGS:
                    stored_style = "unspecified"
                active_style = {
                    "style": stored_style,
                    "custom_style_id": str(custom_obj.id) if (stored_style == "custom" and custom_obj) else None,
                    "custom_style_name": custom_obj.name if (stored_style == "custom" and custom_obj) else "",
                }

        return Response(
            {
                "presets": list_response_style_presets(),
                "custom_styles": custom_styles,
                "active_style": active_style,
            },
            status=status.HTTP_200_OK,
        )


class PersonaResponseStyleUpdateView(APIView):
    """
    Locks a response style (preset slug or custom style id) for a specific user <-> persona chat.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def patch(self, request, persona_id):
        from .models import PersonaRelationshipState, UserResponseStyle

        clean_persona_id = str(persona_id or "").strip()
        user_id = _resolve_style_user_id(request)
        if not user_id:
            return Response({"error": "user_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not clean_persona_id:
            return Response({"error": "persona_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        requested_style = str(request.data.get("response_style") or "").strip().lower()
        custom_style_id = (request.data.get("custom_style_id") or "").strip() or None

        if requested_style not in VALID_RESPONSE_STYLE_SLUGS:
            return Response(
                {"error": "Invalid response_style value."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        custom_obj = None
        if requested_style == "custom":
            if not custom_style_id:
                return Response(
                    {"error": "custom_style_id is required when response_style is 'custom'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            try:
                custom_obj = UserResponseStyle.objects.filter(
                    id=custom_style_id,
                    user_identifier=user_id,
                ).first()
            except Exception:
                custom_obj = None
            if not custom_obj:
                return Response(
                    {"error": "Custom style not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

        rel_state, _ = PersonaRelationshipState.objects.get_or_create(
            user_identifier=user_id,
            persona_identifier=clean_persona_id,
        )
        rel_state.response_style = requested_style
        rel_state.custom_response_style = custom_obj if requested_style == "custom" else None
        rel_state.save(update_fields=["response_style", "custom_response_style", "updated_at"])

        return Response(
            {
                "success": True,
                "persona_id": clean_persona_id,
                "response_style": rel_state.response_style,
                "custom_style_id": str(custom_obj.id) if custom_obj else None,
                "custom_style_name": custom_obj.name if custom_obj else "",
            },
            status=status.HTTP_200_OK,
        )


class CustomResponseStyleView(APIView):
    """Creates a user-owned custom response style (capped at 10 per user)."""
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def post(self, request):
        from response_generator.response_styles import MAX_CUSTOM_STYLES_PER_USER
        from .models import UserResponseStyle

        user_id = _resolve_style_user_id(request)
        if not user_id:
            return Response({"error": "user_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        existing_count = UserResponseStyle.objects.filter(user_identifier=user_id).count()
        if existing_count >= MAX_CUSTOM_STYLES_PER_USER:
            return Response(
                {"error": f"You can save up to {MAX_CUSTOM_STYLES_PER_USER} custom styles."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        name = " ".join(str(request.data.get("name") or "").split())[:40].strip()
        description = " ".join(str(request.data.get("description") or "").split())[:80].strip()
        instruction = sanitize_style_instruction(request.data.get("instruction") or "")

        if not name:
            return Response({"error": "Style name is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not instruction:
            return Response({"error": "Style instruction is required."}, status=status.HTTP_400_BAD_REQUEST)

        user_obj = request.user if (request.user and request.user.is_authenticated) else None
        style = UserResponseStyle.objects.create(
            user=user_obj,
            user_identifier=user_id,
            name=name,
            description=description,
            instruction=instruction,
        )
        return Response(_serialize_custom_style(style), status=status.HTTP_201_CREATED)


class CustomResponseStyleDetailView(APIView):
    """Updates or deletes a user-owned custom response style."""
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def patch(self, request, style_id):
        from .models import UserResponseStyle

        user_id = _resolve_style_user_id(request)
        if not user_id:
            return Response({"error": "user_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        style = UserResponseStyle.objects.filter(id=style_id, user_identifier=user_id).first()
        if not style:
            return Response({"error": "Custom style not found."}, status=status.HTTP_404_NOT_FOUND)

        update_fields = ["updated_at"]
        if "name" in request.data:
            name = " ".join(str(request.data.get("name") or "").split())[:40].strip()
            if not name:
                return Response({"error": "Style name cannot be empty."}, status=status.HTTP_400_BAD_REQUEST)
            style.name = name
            update_fields.append("name")
        if "description" in request.data:
            style.description = " ".join(str(request.data.get("description") or "").split())[:80].strip()
            update_fields.append("description")
        if "instruction" in request.data:
            instruction = sanitize_style_instruction(request.data.get("instruction") or "")
            if not instruction:
                return Response({"error": "Style instruction cannot be empty."}, status=status.HTTP_400_BAD_REQUEST)
            style.instruction = instruction
            update_fields.append("instruction")

        style.save(update_fields=update_fields)
        return Response(_serialize_custom_style(style), status=status.HTTP_200_OK)

    def delete(self, request, style_id):
        from .models import PersonaRelationshipState, UserResponseStyle

        user_id = _resolve_style_user_id(request)
        if not user_id:
            return Response({"error": "user_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        style = UserResponseStyle.objects.filter(id=style_id, user_identifier=user_id).first()
        if not style:
            return Response({"error": "Custom style not found."}, status=status.HTTP_404_NOT_FOUND)

        # Reset any chat locked to this deleted custom style cleanly back to unspecified
        PersonaRelationshipState.objects.filter(
            custom_response_style=style,
        ).update(response_style="unspecified", custom_response_style=None)
        style.delete()

        return Response({"success": True, "deleted_id": str(style_id)}, status=status.HTTP_200_OK)


class ClearPersonaChatView(APIView):
    """
    Permanently clears all messages and Reeve memories for a single (user_id, persona_id) chat.
    Resets conversation tone and conflict stage back to the persona baseline while preserving
    the user's locked response style.
    """
    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [AllowAny]

    def delete(self, request, persona_id):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from .models import Persona, PersonaChatMessage, PersonaRelationshipState

        clean_persona_id = str(persona_id or "").strip()
        user_id = _resolve_style_user_id(request)
        if not user_id:
            return Response({"error": "user_id is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not clean_persona_id:
            return Response({"error": "persona_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        clean_user_id = str(user_id).strip().replace(":", "_").replace("/", "_")
        clean_ns_persona_id = clean_persona_id.replace(":", "_").replace("/", "_")
        canonical_namespace = f"usr_{clean_user_id}_persona_{clean_ns_persona_id}"

        msg_qs = PersonaChatMessage.objects.filter(
            user_identifier=user_id,
            persona_identifier=clean_persona_id,
        )
        namespaces = {
            ns for ns in msg_qs.values_list("namespace", flat=True).distinct() if ns
        }
        namespaces.add(canonical_namespace)

        try:
            persona_obj = Persona.objects.filter(id=clean_persona_id).first()
        except (ValueError, DjangoValidationError):
            persona_obj = None

        initial_stage = (
            int(persona_obj.initial_conflict_stage)
            if (persona_obj and persona_obj.initial_conflict_stage in (0, 2))
            else 0
        )

        with transaction.atomic():
            deleted_count, _ = msg_qs.delete()
            rel_state = PersonaRelationshipState.objects.filter(
                user_identifier=user_id,
                persona_identifier=clean_persona_id,
            ).first()
            if rel_state:
                rel_state.conflict_stage = initial_stage
                rel_state.started_in_conflict = initial_stage > 0
                rel_state.conflict_reason = ""
                rel_state.story_tone = "default"
                rel_state.save(
                    update_fields=[
                        "conflict_stage",
                        "started_in_conflict",
                        "conflict_reason",
                        "story_tone",
                        "updated_at",
                    ]
                )

        # Best-effort Reeve memory wipe + pending WriteBuffer discard (never fail after DB clear)
        reeve_cleared = True
        for ns in namespaces:
            try:
                from threelane_memory.write_buffer import get_write_buffer
                get_write_buffer().discard_speaker(ns)
            except Exception:
                pass
            try:
                clear_user_memories(ns)
            except Exception as exc:
                reeve_cleared = False
                logger.warning("Reeve clear_user_memories failed for %s: %s", ns, exc)

        logger.info(
            "Cleared chat for user=%s persona=%s deleted_count=%d reeve_cleared=%s",
            user_id,
            clean_persona_id,
            deleted_count,
            reeve_cleared,
        )
        return Response(
            {
                "success": True,
                "persona_id": clean_persona_id,
                "deleted_count": deleted_count,
                "conflict_stage": initial_stage,
                "story_tone": "default",
                "reeve_cleared": reeve_cleared,
            },
            status=status.HTTP_200_OK,
        )




