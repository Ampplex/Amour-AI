import uuid
from django.db import models
from django.conf import settings

class Tag(models.Model):
    """
    Canonical persona discovery tag.
    Active tags (`is_active=True`) are curated filter chips shown on the home feed.
    Inactive tags (`is_active=False`) are hidden LLM-suggested candidates queued for review.
    """
    CATEGORY_CHOICES = (
        ("genre", "Genre / Mood"),
        ("trope", "Trope / Dynamic"),
        ("role", "Role / Archetype"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=48, unique=True, db_index=True)
    label = models.CharField(max_length=40)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="trope", db_index=True)
    description = models.CharField(max_length=160, blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    suggestion_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["label"]

    def __str__(self):
        status = "active" if self.is_active else "pending"
        return f"{self.label} ({self.slug}, {status})"


class Persona(models.Model):
    """
    Persona model stored in PostgreSQL (Neon).
    Represents user-created or community avatars with custom identity, 
    border palette, roleplay greeting, and synthesized memory prompt.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="personas",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=120)
    tagline = models.CharField(max_length=255, blank=True, default="")
    age = models.IntegerField(null=True, blank=True, default=21)
    border_color = models.CharField(max_length=32, default="#F43F5E")
    image_url = models.TextField(blank=True, default="")
    INITIAL_CONFLICT_CHOICES = (
        (0, "Romantic / Default"),
        (2, "Estranged / Enemy"),
    )

    greeting = models.TextField(blank=True, default="")
    memory_prompt = models.TextField(blank=True, default="")
    initial_conflict_stage = models.IntegerField(
        null=True,
        blank=True,
        default=None,
        choices=INITIAL_CONFLICT_CHOICES,
        db_index=True,
        help_text="Null = unclassified (auto-detected once on first new chat), 0 = romantic/default, 2 = estranged/enemy.",
    )
    visibility = models.CharField(max_length=20, default="private")  # 'private' or 'public'
    is_community = models.BooleanField(default=False)
    likes_count = models.IntegerField(default=0)
    chats_count = models.IntegerField(default=0)
    publisher_name = models.CharField(max_length=120, blank=True, default="Amour Creator")
    publisher_handle = models.CharField(max_length=120, blank=True, default="@creator")
    publisher_avatar = models.TextField(blank=True, default="")
    search_keywords = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.visibility})"


class PersonaTag(models.Model):
    """
    Join table connecting a Persona to a canonical Tag with provenance (`auto` vs `manual`)
    so re-running LLM tagging never overwrites manually curated admin tags.
    """
    SOURCE_CHOICES = (
        ("auto", "Auto"),
        ("manual", "Manual"),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name="persona_tags")
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name="tagged_personas")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="auto", db_index=True)
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("persona", "tag")
        ordering = ["-is_primary", "tag__label"]

    def __str__(self):
        return f"{self.persona.name} -> {self.tag.slug} ({self.source})"


class PersonaLike(models.Model):
    """
    Tracks likes on community personas.
    Explicitly connects the liking user ID to the persona and the persona poster/creator ID.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name="likes")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="persona_likes",
    )
    user_identifier = models.CharField(max_length=120, db_index=True)
    poster = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="received_persona_likes",
    )
    poster_identifier = models.CharField(max_length=120, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("persona", "user_identifier")

    def __str__(self):
        return f"{self.user_identifier} liked {self.persona.name} (posted by {self.poster_identifier})"


class PublisherFollow(models.Model):
    """
    Tracks publisher follow relationships.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    publisher_handle = models.CharField(max_length=120, db_index=True)
    user_identifier = models.CharField(max_length=120, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("publisher_handle", "user_identifier")


class PersonaChatMessage(models.Model):
    """
    Persistent chat log for Persona conversations stored in PostgreSQL.
    Relates messages directly to user_id, persona_id, and unique Reeve namespace.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="persona_chat_messages",
    )
    user_identifier = models.CharField(max_length=128, db_index=True)
    persona = models.ForeignKey(
        Persona,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="chat_messages",
    )
    persona_identifier = models.CharField(max_length=128, db_index=True)
    namespace = models.CharField(max_length=255, db_index=True)
    sender = models.CharField(max_length=16, db_index=True)  # 'user' or 'bot'
    text = models.TextField()
    conflict_stage = models.IntegerField(default=0, db_index=True)
    client_message_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    response_metadata = models.JSONField(
        default=dict,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["user_identifier", "persona_identifier", "created_at"]),
            models.Index(fields=["namespace", "created_at"]),
            models.Index(fields=["client_message_id"]),
            models.Index(
                fields=["sender", "created_at", "persona_identifier"],
                name="msg_sender_time_persona_idx",
            ),
        ]

    @property
    def user_id(self):
        return self.user_identifier

    @property
    def persona_id(self):
        return self.persona_identifier

    def __str__(self):
        return f"[{self.sender}] {self.user_identifier} <-> {self.persona_identifier} ({self.created_at.strftime('%Y-%m-%d %H:%M')})"


class UserResponseStyle(models.Model):
    """
    User-defined custom response style usable inside the "Your Styles" tab.
    Capped at 10 custom styles per user; can be locked per chat on PersonaRelationshipState.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="custom_response_styles",
    )
    user_identifier = models.CharField(max_length=128, db_index=True)
    name = models.CharField(max_length=40)
    description = models.CharField(max_length=80, blank=True, default="")
    instruction = models.CharField(max_length=240)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["user_identifier", "-updated_at"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.user_identifier})"


class PersonaRelationshipState(models.Model):
    """
    Tracks private relationship dynamic and conflict stage between a specific user and persona.
    Stored in Neon PostgreSQL for 100% user-isolated emotional continuity.
    Stage 2: Estranged / Hostile (holds guarded distance, blocks instant mature flips)
    Stage 1: Guarded / Softening (slow-burn vulnerability and lingering tension)
    Stage 0: Open / Reconciled baseline (normal romantic baseline; overrides cold backstory when started_in_conflict=True)
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_identifier = models.CharField(max_length=128, db_index=True)
    persona_identifier = models.CharField(max_length=128, db_index=True)
    conflict_stage = models.IntegerField(default=0, db_index=True)
    started_in_conflict = models.BooleanField(default=False)
    conflict_reason = models.TextField(blank=True, default="")
    story_tone = models.CharField(max_length=24, default="default", db_index=True)
    response_style = models.CharField(max_length=32, default="unspecified", db_index=True)
    custom_response_style = models.ForeignKey(
        UserResponseStyle,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="active_relationships",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user_identifier", "persona_identifier")
        indexes = [
            models.Index(fields=["user_identifier", "persona_identifier"]),
        ]

    def __str__(self):
        return f"{self.user_identifier} <-> {self.persona_identifier} (Stage {self.conflict_stage}, tone={self.story_tone})"


class UserMemoryKeyBackup(models.Model):
    """
    Stores client-managed zero-knowledge encrypted backup of the user's 256-bit memory key.
    The server NEVER sees the plaintext key or the 12-word recovery phrase.
    Only the client device with the user's recovery phrase can decrypt this blob.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="memory_key_backups",
    )
    user_identifier = models.CharField(max_length=128, unique=True, db_index=True)
    encrypted_blob = models.TextField(help_text="AES-GCM ciphertext of the 256-bit memory key")
    salt = models.CharField(max_length=128, help_text="Random salt for KEK derivation")
    nonce = models.CharField(max_length=128, help_text="AES-GCM initialization vector / nonce")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"MemoryKeyBackup for {self.user_identifier}"


class UserPersonaCustomization(models.Model):
    """
    Stores per-user customized persona details (backstory, greeting, personality)
    when a user edits a publicly published or community persona.
    Ensures that edits reflect ONLY to the user who made them, and never overwrite
    the public persona for other users.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user_identifier = models.CharField(max_length=128, db_index=True)
    persona_identifier = models.CharField(max_length=128, db_index=True)
    custom_name = models.CharField(max_length=120, blank=True, default="")
    custom_tagline = models.CharField(max_length=255, blank=True, default="")
    custom_greeting = models.TextField(blank=True, default="")
    custom_memory_prompt = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user_identifier", "persona_identifier")
        indexes = [
            models.Index(fields=["user_identifier", "persona_identifier"]),
        ]

    def __str__(self):
        return f"UserPersonaCustomization({self.user_identifier} -> {self.persona_identifier})"


class ContentReport(models.Model):
    """
    In-app reports for AI-generated content (messages, personas, avatars)
    to comply with Google Play Store AI-Generated Content Policy.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="content_reports",
    )
    user_identifier = models.CharField(max_length=128, blank=True, default="", db_index=True)
    reporter_email = models.EmailField(blank=True, default="", db_index=True)
    content_type = models.CharField(max_length=32, default="message", db_index=True)  # 'message' or 'persona'
    content_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    persona_id = models.CharField(max_length=128, blank=True, default="", db_index=True)
    persona_name = models.CharField(max_length=120, blank=True, default="")
    reported_text = models.TextField(blank=True, default="")
    reason = models.CharField(max_length=64, db_index=True)
    details = models.TextField(blank=True, default="")
    status = models.CharField(max_length=32, default="pending", db_index=True)  # 'pending', 'reviewed', 'actioned', 'dismissed'
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["content_type", "created_at"]),
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self):
        return f"Report [{self.content_type}] {self.reason} - {self.persona_name} ({self.status})"


