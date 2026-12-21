import json
import time
from django.core.management.base import BaseCommand
from memory.models import Persona, Tag
from memory.tag_service import assign_tags_to_persona, seed_default_tags


class Command(BaseCommand):
    help = "Seed curated Tags and classify existing personas via Bedrock (preserving manual overrides)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview assigned tags and suggested candidates without writing to the database.",
        )
        parser.add_argument(
            "--seed-only",
            action="store_true",
            help="Only seed default active tags and exit.",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=1.5,
            help="Delay in seconds between Bedrock calls to avoid throttling.",
        )
        parser.add_argument(
            "--only-untagged",
            action="store_true",
            help="Skip personas that already have at least one PersonaTag.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        seed_only = options["seed_only"]
        sleep_s = max(0.0, float(options["sleep"]))
        only_untagged = options["only_untagged"]

        if not dry_run:
            created = seed_default_tags()
            self.stdout.write(f"Seeded {created} new active tag(s).")
            if seed_only:
                return

        active_tags = [
            {"slug": t.slug, "label": t.label, "description": t.description}
            for t in Tag.objects.filter(is_active=True).order_by("slug")
        ]
        if not active_tags and dry_run:
            from memory.tag_service import SEED_TAGS
            active_tags = [{"slug": s, "label": l, "description": d} for s, l, _c, d in SEED_TAGS]

        qs = Persona.objects.all().order_by("-chats_count", "name")
        if only_untagged:
            qs = qs.filter(persona_tags__isnull=True)

        total = qs.count()
        self.stdout.write(f"{'[DRY-RUN] ' if dry_run else ''}Classifying {total} persona(s)...")

        rows = []
        called_once = False
        for idx, persona in enumerate(qs, start=1):
            has_text = bool((persona.memory_prompt or "").strip() or (persona.greeting or "").strip())
            if has_text and called_once and sleep_s > 0:
                time.sleep(sleep_s)
            if has_text:
                called_once = True

            result = assign_tags_to_persona(persona, active_tags=active_tags, dry_run=dry_run)
            if result["status"] == "transient_error" and has_text:
                time.sleep(max(sleep_s * 2, 5.0))
                result = assign_tags_to_persona(persona, active_tags=active_tags, dry_run=dry_run)

            entry = {
                "name": persona.name,
                "visibility": persona.visibility,
                "initial_conflict_stage": persona.initial_conflict_stage,
                "status": result["status"],
                "tags": result["tags"],
                "suggested_tags": result["suggested_tags"],
            }
            rows.append(entry)
            self.stdout.write(
                f"[{idx}/{total}] {persona.name} ({persona.visibility}, stage={persona.initial_conflict_stage}): "
                f"tags={entry['tags']} suggested={entry['suggested_tags']} [{entry['status']}]"
            )

        if dry_run:
            self.stdout.write(json.dumps(rows, indent=2))
        else:
            self.stdout.write(self.style.SUCCESS(f"Done tagging {len(rows)} persona(s)."))
