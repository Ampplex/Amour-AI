from rest_framework import serializers
from .models import Persona, PersonaChatMessage, PersonaTag, Tag


class PersonaChatMessageSerializer(serializers.ModelSerializer):
    user_id = serializers.CharField(source="user_identifier", read_only=True)
    persona_id = serializers.CharField(source="persona_identifier", read_only=True)

    class Meta:
        model = PersonaChatMessage
        fields = [
            "id",
            "client_message_id",
            "user_id",
            "persona_id",
            "namespace",
            "sender",
            "text",
            "conflict_stage",
            "response_metadata",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "response_metadata",
        ]


class PersonaTagSerializer(serializers.ModelSerializer):
    slug = serializers.CharField(source="tag.slug", read_only=True)
    name = serializers.CharField(source="tag.label", read_only=True)
    category = serializers.CharField(source="tag.category", read_only=True)

    class Meta:
        model = PersonaTag
        fields = ["slug", "name", "category", "is_primary"]


class PersonaSerializer(serializers.ModelSerializer):
    creator_name = serializers.CharField(source="creator.name", read_only=True, default="Anonymous")
    creator_id = serializers.CharField(source="creator.id", read_only=True, default=None)
    creator_username = serializers.CharField(source="creator.username", read_only=True, default=None)
    tags = serializers.SerializerMethodField()

    class Meta:
        model = Persona
        fields = [
            "id",
            "name",
            "tagline",
            "age",
            "border_color",
            "image_url",
            "greeting",
            "memory_prompt",
            "initial_conflict_stage",
            "visibility",
            "is_community",
            "likes_count",
            "chats_count",
            "publisher_name",
            "publisher_handle",
            "publisher_avatar",
            "tags",
            "creator_name",
            "creator_id",
            "creator_username",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_tags(self, instance):
        # Use prefetched persona_tags when available to avoid N+1 queries
        prefetched = getattr(instance, "_prefetched_objects_cache", {}).get("persona_tags")
        items = (
            [pt for pt in prefetched if pt.tag.is_active]
            if prefetched is not None
            else list(instance.persona_tags.filter(tag__is_active=True).select_related("tag"))
        )
        return PersonaTagSerializer(items, many=True).data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        creator = instance.creator
        if creator:
            if creator.username:
                data["publisher_handle"] = f"@{creator.username}"
            elif not data.get("publisher_handle"):
                data["publisher_handle"] = "@creator"
            if creator.name:
                data["publisher_name"] = creator.name
            if creator.picture:
                data["publisher_avatar"] = creator.picture
        return data
