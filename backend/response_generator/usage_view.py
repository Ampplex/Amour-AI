from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate, TruncHour
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from authentication.console_auth import is_console_authorized
from .models import LLMRequestMetric

User = get_user_model()


@method_decorator(never_cache, name="dispatch")
class LLMUsageView(View):
    """Return prompt-free LLM usage analytics to authorized console administrators."""

    def get(self, request):
        if not is_console_authorized(request):
            return JsonResponse({"error": "Admin credentials required"}, status=403)

        now = timezone.now()
        since_24h = now - timedelta(hours=24)
        since_7d = now - timedelta(days=7)
        current_tz = timezone.get_current_timezone()
        now_local = now.astimezone(current_tz)
        current_hour = now_local.replace(minute=0, second=0, microsecond=0)
        hour_starts = [current_hour - timedelta(hours=offset) for offset in range(23, -1, -1)]
        today_local = now_local.date()
        day_starts = [today_local - timedelta(days=offset) for offset in range(6, -1, -1)]
        seven_day_window_start = datetime.combine(day_starts[0], time.min, tzinfo=current_tz)
        current_metrics = LLMRequestMetric.objects.filter(created_at__gte=since_24h)
        summary = current_metrics.aggregate(
            requests=Count("id"),
            successes=Count("id", filter=Q(status="success")),
            failures=Count("id", filter=Q(status="error")),
            rate_limited=Count("id", filter=Q(status="rate_limited")),
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            average_latency_ms=Avg("duration_ms"),
        )

        model_usage = list(
            LLMRequestMetric.objects.filter(created_at__gte=since_7d)
            .values("provider", "model")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
                average_latency_ms=Avg("duration_ms"),
            )
            .order_by("-requests", "provider", "model")[:25]
        )
        for row in model_usage:
            row["input_tokens"] = row["input_tokens"] or 0
            row["output_tokens"] = row["output_tokens"] or 0
            row["average_latency_ms"] = (
                round(row["average_latency_ms"], 1)
                if row["average_latency_ms"] is not None
                else 0
            )

        hourly_rows = (
            LLMRequestMetric.objects.filter(created_at__gte=hour_starts[0])
            .annotate(hour=TruncHour("created_at", tzinfo=current_tz))
            .values("hour")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
                average_latency_ms=Avg("duration_ms"),
            )
        )
        hourly_by_key = {}
        for row in hourly_rows:
            bucket = row["hour"]
            if bucket is None:
                continue
            if timezone.is_naive(bucket):
                bucket = timezone.make_aware(bucket, current_tz)
            bucket_local = bucket.astimezone(current_tz).replace(minute=0, second=0, microsecond=0)
            hourly_by_key[bucket_local.isoformat()] = row

        hourly_usage = []
        for h_start in hour_starts:
            row = hourly_by_key.get(h_start.isoformat())
            hourly_usage.append({
                "hour": h_start.isoformat(),
                "label": h_start.strftime("%H:%M"),
                "requests": row["requests"] if row else 0,
                "successes": row["successes"] if row else 0,
                "failures": row["failures"] if row else 0,
                "rate_limited": row["rate_limited"] if row else 0,
                "input_tokens": (row["input_tokens"] or 0) if row else 0,
                "output_tokens": (row["output_tokens"] or 0) if row else 0,
                "average_latency_ms": (
                    round(row["average_latency_ms"], 1)
                    if row and row["average_latency_ms"] is not None
                    else 0
                ),
            })

        daily_rows = (
            LLMRequestMetric.objects.filter(created_at__gte=seven_day_window_start)
            .annotate(day=TruncDate("created_at", tzinfo=current_tz))
            .values("day")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
            )
            .order_by("day")
        )
        daily_by_key = {row["day"].isoformat(): row for row in daily_rows if row["day"] is not None}
        daily_usage = []
        for day_date in day_starts:
            iso = day_date.isoformat()
            row = daily_by_key.get(iso)
            daily_usage.append({
                "day": iso,
                "requests": row["requests"] if row else 0,
                "successes": row["successes"] if row else 0,
                "failures": row["failures"] if row else 0,
                "rate_limited": row["rate_limited"] if row else 0,
                "input_tokens": (row["input_tokens"] or 0) if row else 0,
                "output_tokens": (row["output_tokens"] or 0) if row else 0,
            })

        quota_base = (
            LLMRequestMetric.objects.filter(
                created_at__gte=since_7d,
                provider="groq",
            )
            .exclude(
                rate_limit_limit_requests__isnull=True,
                rate_limit_remaining_requests__isnull=True,
                rate_limit_limit_tokens__isnull=True,
                rate_limit_remaining_tokens__isnull=True,
            )
        )
        quota_models = list(
            quota_base.values_list("provider", "model").order_by().distinct()
        )
        quota_snapshots = []
        for provider, model in quota_models:
            metric = (
                quota_base.filter(provider=provider, model=model)
                .order_by("-created_at")
                .values(
                    "provider",
                    "model",
                    "created_at",
                    "rate_limit_limit_requests",
                    "rate_limit_remaining_requests",
                    "rate_limit_reset_requests",
                    "rate_limit_limit_tokens",
                    "rate_limit_remaining_tokens",
                    "rate_limit_reset_tokens",
                )
                .first()
            )
            if metric:
                metric["observed_at"] = metric.pop("created_at").isoformat()
                quota_snapshots.append(metric)
        quota_snapshots.sort(key=lambda item: item["observed_at"], reverse=True)

        recent_window = (request.GET.get("recent_window") or "24h").strip().lower()
        if recent_window not in ("24h", "7d", "30d", "all"):
            recent_window = "24h"
        try:
            recent_limit = int(request.GET.get("recent_limit") or 50)
        except (TypeError, ValueError):
            recent_limit = 50
        recent_limit = max(10, min(200, recent_limit))
        search = (request.GET.get("search") or "").strip()

        recent_qs = LLMRequestMetric.objects.select_related("user", "persona").only(
            "created_at",
            "provider",
            "model",
            "purpose",
            "status",
            "duration_ms",
            "input_tokens",
            "output_tokens",
            "response_status",
            "error_type",
            "user_identifier",
            "persona_identifier",
            "persona_name",
            "user__id",
            "user__name",
            "user__email",
            "user__username",
            "persona__id",
            "persona__name",
            "persona__visibility",
        )
        if recent_window == "24h":
            recent_qs = recent_qs.filter(created_at__gte=since_24h)
        elif recent_window == "7d":
            recent_qs = recent_qs.filter(created_at__gte=since_7d)
        elif recent_window == "30d":
            recent_qs = recent_qs.filter(created_at__gte=now - timedelta(days=30))

        if search:
            recent_qs = recent_qs.filter(
                Q(user_identifier__icontains=search)
                | Q(user__name__icontains=search)
                | Q(user__email__icontains=search)
                | Q(user__username__icontains=search)
                | Q(persona_identifier__icontains=search)
                | Q(persona_name__icontains=search)
                | Q(persona__name__icontains=search)
                | Q(model__icontains=search)
                | Q(provider__icontains=search)
                | Q(purpose__icontains=search)
                | Q(error_type__icontains=search)
            )

        recent_total = recent_qs.count()
        recent_objs = list(recent_qs.order_by("-created_at")[:recent_limit])

        fallback_user_ids = {
            obj.user_identifier
            for obj in recent_objs
            if obj.user_id is None
            and obj.user_identifier
            and obj.user_identifier.strip().lower() not in ("guest", "anonymous")
        }
        fallback_users = {}
        if fallback_user_ids:
            fallback_users = {
                str(u["id"]): u
                for u in User.objects.filter(id__in=fallback_user_ids).values(
                    "id", "name", "email", "username"
                )
            }

        recent_requests = []
        for obj in recent_objs:
            uid = (obj.user_identifier or "").strip()
            user_is_guest = uid.lower() in ("guest", "anonymous")
            u_name = ""
            u_email = ""
            u_username = ""
            if obj.user is not None:
                u_name = obj.user.name or ""
                u_email = obj.user.email or ""
                u_username = obj.user.username or ""
            elif uid in fallback_users:
                fu = fallback_users[uid]
                u_name = fu.get("name") or ""
                u_email = fu.get("email") or ""
                u_username = fu.get("username") or ""

            p_name = ""
            p_visibility = ""
            if obj.persona is not None:
                p_name = obj.persona.name or obj.persona_name or ""
                p_visibility = obj.persona.visibility or ""
            else:
                p_name = obj.persona_name or ""

            recent_requests.append({
                "created_at": obj.created_at.isoformat(),
                "provider": obj.provider,
                "model": obj.model,
                "purpose": obj.purpose,
                "status": obj.status,
                "duration_ms": obj.duration_ms,
                "input_tokens": obj.input_tokens,
                "output_tokens": obj.output_tokens,
                "response_status": obj.response_status,
                "error_type": obj.error_type,
                "user_id": uid,
                "user_name": u_name,
                "user_email": u_email,
                "user_username": u_username,
                "user_is_guest": user_is_guest,
                "persona_id": (obj.persona_identifier or "").strip(),
                "persona_name": p_name,
                "persona_visibility": p_visibility,
            })

        response = JsonResponse({
            "generated_at": now.isoformat(),
            "timezone": str(current_tz),
            "window_start": since_24h.isoformat(),
            "recent_window": recent_window,
            "recent_limit": recent_limit,
            "recent_total": recent_total,
            "summary": {
                key: (round(value, 1) if key == "average_latency_ms" and value is not None else value or 0)
                for key, value in summary.items()
            },
            "models": model_usage,
            "hourly": hourly_usage,
            "daily": daily_usage,
            "quota_snapshots": quota_snapshots,
            "recent": recent_requests,
        })
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response
