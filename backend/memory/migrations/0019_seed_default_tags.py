from django.db import migrations

from memory.tag_service import SEED_TAGS


def seed_tags(apps, schema_editor):
    Tag = apps.get_model("memory", "Tag")
    for slug, label, category, description in SEED_TAGS:
        Tag.objects.get_or_create(
            slug=slug,
            defaults={
                "label": label,
                "category": category,
                "description": description,
                "is_active": True,
            },
        )


def unseed_tags(apps, schema_editor):
    # Safe no-op rollback so user-assigned PersonaTags or promoted tags aren't destructively wiped
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("memory", "0018_tag_persona_search_keywords_personatag"),
    ]

    operations = [
        migrations.RunPython(seed_tags, unseed_tags),
    ]
