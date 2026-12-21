from rest_framework import serializers
from .models import Persona, PersonaChatMessage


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


class PersonaSerializer(serializers.ModelSerializer):
    creator_name = serializers.CharField(source="creator.name", read_only=True, default="Anonymous")
    creator_id = serializers.CharField(source="creator.id", read_only=True, default=None)
    creator_username = serializers.CharField(source="creator.username", read_only=True, default=None)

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
            "creator_name",
            "creator_id",
            "creator_username",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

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
