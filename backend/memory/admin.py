from django.contrib import admin
from .models import (
    Persona,
    Tag,
    PersonaTag,
    PersonaLike,
    PublisherFollow,
    PersonaChatMessage,
    PersonaRelationshipState,
    UserResponseStyle,
    UserMemoryKeyBackup,
    ContentReport,
)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("label", "slug", "category", "is_active", "suggestion_count", "updated_at")
    search_fields = ("label", "slug", "description")
    list_filter = ("is_active", "category")
    readonly_fields = ("id", "suggestion_count", "created_at", "updated_at")
    ordering = ("-is_active", "-suggestion_count", "label")
    actions = ("promote_to_active", "deactivate_tags")

    @admin.action(description="Promote selected suggested tags to active filter chips")
    def promote_to_active(self, request, queryset):
        queryset.update(is_active=True)

    @admin.action(description="Hide selected tags from active filter chips")
    def deactivate_tags(self, request, queryset):
        queryset.update(is_active=False)


class PersonaTagInline(admin.TabularInline):
    model = PersonaTag
    extra = 1
    autocomplete_fields = ("tag",)
    fields = ("tag", "source", "is_primary")


@admin.register(Persona)
class PersonaAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "publisher_name",
        "visibility",
        "is_community",
        "initial_conflict_stage",
        "likes_count",
        "chats_count",
        "age",
        "created_at",
    )
    search_fields = ("name", "tagline", "publisher_name", "publisher_handle", "greeting", "memory_prompt")
    list_filter = ("visibility", "is_community", "initial_conflict_stage", "created_at")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (PersonaTagInline,)
    ordering = ("-created_at",)
    fieldsets = (
        ("Basic Info", {
            "fields": ("id", "name", "tagline", "age", "border_color", "image_url")
        }),
        ("Roleplay & Memory Prompts", {
            "fields": ("greeting", "memory_prompt", "initial_conflict_stage", "search_keywords")
        }),
        ("Community & Stats", {
            "fields": ("visibility", "is_community", "creator", "publisher_name", "publisher_handle", "publisher_avatar", "likes_count", "chats_count")
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )

    def save_model(self, request, obj, form, change):
        if (
            change
            and ("memory_prompt" in form.changed_data or "greeting" in form.changed_data)
            and "initial_conflict_stage" not in form.changed_data
        ):
            obj.initial_conflict_stage = None
        super().save_model(request, obj, form, change)


@admin.register(PersonaChatMessage)
class PersonaChatMessageAdmin(admin.ModelAdmin):
    list_display = (
        "sender",
        "user_identifier",
        "persona_identifier",
        "conflict_stage",
        "short_text",
        "created_at",
    )
    search_fields = ("text", "user_identifier", "persona_identifier", "client_message_id", "namespace")
    list_filter = ("sender", "conflict_stage", "created_at")
    readonly_fields = ("id", "created_at")
    ordering = ("-created_at",)

    def short_text(self, obj):
        txt = obj.text or ""
        if txt.startswith("enc:v2:zk:"):
            return "🔒 [Zero-Knowledge Client Encrypted]"
        if txt.startswith("enc:v2:srv:") or txt.startswith("enc:v2:"):
            return "🛡️ [AES-256 Encrypted at Rest]"
        return txt[:80] + ("..." if len(txt) > 80 else "")
    short_text.short_description = "Message"


@admin.register(UserResponseStyle)
class UserResponseStyleAdmin(admin.ModelAdmin):
    list_display = ("name", "user_identifier", "description", "updated_at")
    search_fields = ("name", "user_identifier", "description", "instruction")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-updated_at",)


@admin.register(PersonaRelationshipState)
class PersonaRelationshipStateAdmin(admin.ModelAdmin):
    list_display = (
        "user_identifier",
        "persona_identifier",
        "conflict_stage",
        "started_in_conflict",
        "response_style",
        "custom_response_style",
        "updated_at",
    )
    search_fields = ("user_identifier", "persona_identifier", "conflict_reason", "response_style")
    list_filter = ("conflict_stage", "started_in_conflict", "response_style", "created_at", "updated_at")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(PersonaLike)
class PersonaLikeAdmin(admin.ModelAdmin):
    list_display = ("user_identifier", "persona", "poster_identifier", "created_at")
    search_fields = ("user_identifier", "poster_identifier", "persona__name")
    list_filter = ("created_at",)
    readonly_fields = ("id", "created_at")


@admin.register(PublisherFollow)
class PublisherFollowAdmin(admin.ModelAdmin):
    list_display = ("publisher_handle", "user_identifier", "created_at")
    search_fields = ("publisher_handle", "user_identifier")
    list_filter = ("created_at",)
    readonly_fields = ("id", "created_at")


@admin.register(UserMemoryKeyBackup)
class UserMemoryKeyBackupAdmin(admin.ModelAdmin):
    list_display = ("user_identifier", "created_at", "updated_at")
    search_fields = ("user_identifier",)
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ContentReport)
class ContentReportAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "content_type",
        "reason",
        "persona_name",
        "reporter_email",
        "status",
        "created_at",
    )
    search_fields = (
        "persona_name",
        "reporter_email",
        "user_identifier",
        "reported_text",
        "details",
        "reason",
    )
    list_filter = ("content_type", "status", "reason", "created_at")
    readonly_fields = ("id", "created_at")
    ordering = ("-created_at",)

